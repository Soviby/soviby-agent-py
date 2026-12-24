"""一次提问。模型和工具交给 Pydantic AI，循环在它里面。"""

import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

# 不设的话，Pydantic AI 第一次被 import 会在终端打一段 Logfire 的广告。
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

import pydantic_ai
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    RetryPromptPart,
    ToolCallPart,
    ToolReturnPart,
)

from app.agent_loop.llm import ChatDeepSeek
from app.agent_loop.prompt import get_system_prompt
from app.mcp.manager import manager as mcp_manager
from app.tools.registry import Tools
from app.tools import tools as registered_tools

logger = logging.getLogger(__name__)

# agent loop 循环的核心逻辑

class Agent:
    def __init__(self, task: str, *, llm: ChatDeepSeek | None = None, tools: Tools | None = None) -> None:
        self.task = task # message 本次用户的问题
        self.llm = llm or ChatDeepSeek()
        self.tools = registered_tools if tools is None else tools # registered tools 天然就是带了已注册 tool 的 pydantic tool 对象， 这个 tool 对象会在未来被 pydantic 转换对应的 json  

    async def stream(self, history: list[ModelMessage] | None = None) -> AsyncIterator[str]:
        model = self.llm.pydantic_model() # 调用pydantic_model 也就是拿到了 pydantic 的那个 openai 的 class 实例
        logger.info("role: user --- %s", self.task)
        agent = pydantic_ai.Agent( # pydantic的 agent 实例帮我们搞定了 和 llm 的交互 也帮我们搞定了类型注解到 ai json 对象的转换
            model,
            # 系统提示每轮现取：人设来自配置，「可用技能」清单来自技能管理器（启停/删除下轮即生效）
            instructions=get_system_prompt(),
            tools=self.tools.functions,
            # MCP 工具集：服务启动时从 data/mcp/servers.json 连接并发现工具（见 app/mcp/manager.py），
            # 这里只带「已连接」的——连接失败/停用的服务被管理器排除，不影响对话
            toolsets=mcp_manager.agent_toolsets(),
        )
        # 本次的问题 + history 历史记录
        # 用 iter() 逐节点流式，不用 run_stream：它会把「第一段文本」当最终输出并停止图——
        # 模型先说一句"我先调用工具"再调工具时，回复就只剩那一句、工具之后不再发请求
        # （官方文档明确：要跑到图完成并流式输出，用 agent.iter()）
        # 产出两种事件：{"type": "text"} 文本增量（外层按 token 事件下发，老协议不变），
        # {"type": "tool_call"/"tool_result"} 思考过程步骤——这轮调了哪个技能/MCP/工具，给聊天窗口展示
        chunks: list[str] = []
        pending: dict[str, tuple[str, str]] = {}  # tool_call_id -> (kind, target)：返回事件从这查归属
        async with agent.iter(self.task, message_history=history or []) as run:
            async for node in run:
                if pydantic_ai.Agent.is_model_request_node(node):
                    # 模型请求轮：文本增量实时往外吐（含"先说一句再调工具"的那一段）
                    async with node.stream(run.ctx) as stream:
                        async for delta in stream.stream_text(delta=True, debounce_by=None):
                            logger.debug("delta: --- %s", delta)  # 每个 token 一行，量大降为 debug
                            chunks.append(delta)
                            yield {"type": "text", "text": delta} # 让外部的sse 可以把这一块直接下发给客户端
                elif pydantic_ai.Agent.is_call_tools_node(node):
                    # 工具执行轮：消费事件推进图，顺手把每个工具的调用/返回转成思考过程步骤往外吐
                    # （调用/完成日志仍由工具钩子与 _log_trace 记，这里不改日志行为）
                    async with node.stream(run.ctx) as stream:
                        async for event in stream:
                            step = _step_of(event, pending)
                            if step is not None:
                                yield step
            _log_trace(run.all_messages())
        answer = "".join(chunks)
        logger.info("本轮响应回复 --- %s", answer)


def _log_trace(messages: list[Any]) -> None:
    for message in messages:
        for part in getattr(message, "parts", ()):
            if isinstance(part, ToolCallPart):
                logger.info("role: assistant 调用 tools --- %s %s", part.tool_name, _show(part.args))
            elif isinstance(part, ToolReturnPart):
                logger.info("role: tool --- %s", _show(part.content))


def _show(value: object) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


# ---------- 思考过程：把 pydantic-ai 的工具事件转成聊天窗口的步骤 ----------

# app/tools/skills.py 注册的四个技能工具：按「技能」归类展示，target 取参数里的技能名；
# MCP 工具按连接时的名字前缀归到服务（mcp_manager.tool_owner），其余都是内置工具
SKILL_TOOL_NAMES = {"read_skill", "read_skill_file", "write_skill_file", "run_skill_script"}
ARGS_BRIEF_LIMIT = 300  # 步骤里参数/返回摘要的长度上限：前端多行完整显示，特别长的尾部仍截断


def _step_of(event: Any, pending: dict[str, tuple[str, str]]) -> dict[str, Any] | None:
    """pydantic-ai 的工具事件 → 思考过程步骤；其余事件返回 None 直接忽略。"""
    if isinstance(event, FunctionToolCallEvent):
        part = event.part
        args = _args_of(part)
        kind, target = _classify(part.tool_name, args)
        if part.tool_call_id:
            pending[part.tool_call_id] = (kind, target)
        return {
            "type": "tool_call",
            "kind": kind,
            "name": part.tool_name,
            "target": target,
            "args": _brief(_show(args)),
        }
    if isinstance(event, FunctionToolResultEvent):
        part = event.part  # ToolReturnPart（成功）或 RetryPromptPart（校验失败重试）
        kind, target = pending.get(part.tool_call_id, _classify(part.tool_name, None))
        return {
            "type": "tool_result",
            "kind": kind,
            "name": part.tool_name,
            "target": target,
            # 成功返回 outcome 是 None（旧历史消息没记录）或 "success"；2.68 运行时失败/拒绝带
            # outcome="failed"/"denied" 等，弃用的 RetryPromptPart（无 outcome 字段）兜底仍算失败
            "ok": getattr(part, "outcome", None) in (None, "success") and not isinstance(part, RetryPromptPart),
            "brief": _brief(_show(getattr(part, "content", ""))),
        }
    return None


def _classify(name: str, args: Any) -> tuple[str, str]:
    """工具归类：skill=技能工具（target=技能名）、mcp=MCP 工具（target=服务名）、tool=内置工具。"""
    if name in SKILL_TOOL_NAMES:
        skill = args.get("name") if isinstance(args, dict) else None
        return "skill", str(skill or "")
    owner = mcp_manager.tool_owner(name)
    if owner is not None:
        return "mcp", owner
    return "tool", ""


def _args_of(part: ToolCallPart) -> Any:
    args = getattr(part, "args", None)
    if isinstance(args, str):  # 有的模型/适配层把参数当 JSON 字符串放，统一转成 dict
        try:
            return json.loads(args)
        except ValueError:
            return args
    return args


def _brief(text: str) -> str:
    text = " ".join(str(text).split())  # 压成单行
    if len(text) > ARGS_BRIEF_LIMIT:
        return text[:ARGS_BRIEF_LIMIT] + "…"
    return text
