"""MCP 服务管理器：应用启动时连接配置里的所有服务，发现工具、写日志、交给 Agent。

工作方式（每次重启自动执行）：
1. 读 data/mcp/servers.json（与 data/agent.sqlite 同目录，Claude Desktop 同款 mcpServers 格式）；
2. 逐个连接：stdio 型拉起子进程，流式 HTTP 型连 URL；失败只记日志，不影响应用启动；
3. 连接成功后 tools/list 发现全部工具，逐个写「工具注册」日志；
4. 已连接的工具集注入每轮对话的 Agent，工具名自动加「服务名_」前缀防撞车；
5. 连接失败的服务由守护任务每 30 秒自动重连；管理员面板可看状态/日志、增删启停。

安全边界：stdio 子进程只继承系统级环境变量（PATH 等），不把 .env 里的 API Key 带给它；
配置里 env/headers 的值在管理接口里打码返回。
"""

import asyncio
import contextlib
import json
import logging
import os
import time
from dataclasses import dataclass, field, replace
from typing import Any

from fastmcp.client.transports import StdioTransport
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.toolsets.abstract import AbstractToolset

from app.mcp import config as mcp_config
from app.mcp.log import McpLogLine, mcp_log

# 连接失败后的自动重连间隔（秒）
RETRY_INTERVAL = 30
# 连接初始化的默认超时（秒），servers.json 里 timeout 可覆盖
DEFAULT_TIMEOUT = 15
# 工具调用超时（秒）：fastmcp Client 对单次请求默认不设超时（timeout=None），对端挂起时
# 这一轮对话会永远等下去——SSE 无输出、浏览器发送按钮锁死。这里统一兜底，到点取消本次调用，
# pydantic-ai 会把它作为失败的工具结果交给模型（可重试或改路）；连接本身不动，
# 真坏了由失败状态触发 30 秒守护重连。
TOOL_CALL_TIMEOUT = 60
# 模型端对工具名的长度上限（OpenAI 兼容接口 64），工具描述截断阈值
TOOL_NAME_LIMIT = 64
TOOL_DESC_LIMIT = 1024
# 管理面板「查看工具」里单条描述的展示上限（完整描述已按 TOOL_DESC_LIMIT 截过）
TOOL_DESC_DISPLAY_LIMIT = 200
# stdio 子进程继承的系统级环境变量白名单：MCP 服务要 PATH/HOME 才能找到自己的运行时，
# 但应用的 .env（DEEPSEEK_API_KEY、AUTH_SECRET……）不能泄给它
STDIO_ENV_WHITELIST = (
    "PATH", "HOME", "USERPROFILE", "SystemRoot", "SYSTEMROOT", "ComSpec", "COMSPEC",
    "PATHEXT", "SystemDrive", "SYSTEMDRIVE", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA",
    "LANG", "LC_ALL", "TERM",
)


# MCP 日志：环形缓冲挂在 "app.mcp" 命名空间（见 app/mcp/log.py），stdout 输出由 app/logger.py 统一装
logger = logging.getLogger(__name__)


@dataclass
class ServerState:
    name: str
    transport: str = "stdio"  # stdio | http
    entry: dict[str, Any] = field(default_factory=dict)  # 配置原条目（内部含 _transport）
    status: str = "disabled"  # connecting / connected / failed / disabled
    error: str = ""
    tools: list[str] = field(default_factory=list)  # 带前缀的完整工具名
    tool_details: list[dict[str, str]] = field(default_factory=list)  # 工具名 + 描述，管理面板「查看工具」用
    toolset: AbstractToolset[Any] | None = None  # 带前缀的，注入 Agent 用
    stack: contextlib.AsyncExitStack | None = None  # 连接的进出外壳：AsyncExitStack 官方 API（async with 的程序化形态），断开=aclose


class GuardedMCPToolset(MCPToolset):
    """带护栏的 MCP 工具集：名字超长的工具跳过、描述超长的截断。

    模型端（OpenAI 兼容接口）对工具名 64 字符、描述 1024 字符有上限，
    一个不守规矩的 MCP 服务不该把整轮对话炸掉。
    """

    output_prefix_len: int = 0  # manager 在连接前赋值：前缀长度 + 下划线 1

    async def get_tools(self, ctx: Any) -> dict[str, Any]:
        tools = await super().get_tools(ctx)
        kept: dict[str, Any] = {}
        budget = TOOL_NAME_LIMIT - self.output_prefix_len
        for name, tool in tools.items():
            if len(name) > budget:
                logger.warning(
                    "工具 %s 名字过长（>%d 字符），已跳过", name, budget, extra={"server": str(self.id or "-")}
                )
                continue
            description = tool.tool_def.description
            if description and len(description) > TOOL_DESC_LIMIT:
                tool = replace(
                    tool,
                    tool_def=replace(tool.tool_def, description=description[: TOOL_DESC_LIMIT - 1] + "…"),
                )
            kept[name] = tool
        return kept


def _brief_error(error: BaseException) -> str:
    """异常 → 一句人话（写日志和状态用）。"""
    if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
        return "连接超时（可以在配置里调大 timeout）"
    if isinstance(error, FileNotFoundError):
        return "命令不存在（检查 command 是否在 PATH 里）"
    text = str(error).strip() or type(error).__name__
    return f"{type(error).__name__}: {text[:200]}"


class McpManager:
    def __init__(self) -> None:
        self._states: dict[str, ServerState] = {}
        self._op_lock = asyncio.Lock()  # 结构性操作（连接/断开/改配置）串行化
        self._supervisor: asyncio.Task[None] | None = None

    # ---------- 配置 ----------

    def load_config(self) -> list[str]:
        """读 servers.json 到内存（只解析，不连接）。返回配置问题清单。"""
        entries, problems = mcp_config.load_entries()
        self._states = {
            name: ServerState(name=name, transport=entry["_transport"], entry=entry)
            for name, entry in entries.items()
        }
        count = len(entries)
        disabled = sum(1 for entry in entries.values() if not mcp_config.entry_enabled(entry))
        logger.info("配置加载完成：%d 个服务（%s）", count, ", ".join(entries) if entries else "无")
        if disabled:
            logger.info("其中 %d 个处于停用状态", disabled)
        return problems

    # ---------- 生命周期 ----------

    async def start(self) -> None:
        """应用启动时调用（作为后台任务，不阻塞端口监听）。"""
        self.load_config()
        self._supervisor = asyncio.create_task(self._supervise(), name="mcp-supervisor")
        await self._connect_all_locked()

    async def stop(self) -> None:
        """应用退出时调用：停守护、断开所有连接。"""
        if self._supervisor is not None:
            self._supervisor.cancel()
            try:
                await self._supervisor
            except (asyncio.CancelledError, Exception):
                pass
            self._supervisor = None
        async with self._op_lock:
            for name in list(self._states):
                await self._disconnect_locked(name, quiet=True)
        logger.info("已断开全部 MCP 服务")

    async def reload(self) -> None:
        """管理员「重新加载」：断开全部 → 重读配置 → 重连。"""
        async with self._op_lock:
            for name in list(self._states):
                await self._disconnect_locked(name, quiet=True)
            self.load_config()
            await self._connect_all_locked()

    async def _supervise(self) -> None:
        while True:
            await asyncio.sleep(RETRY_INTERVAL)
            for state in list(self._states.values()):
                if state.status != "failed":
                    continue
                logger.warning("自动重连（每 %s 秒一次）", RETRY_INTERVAL, extra={"server": state.name})
                try:
                    async with self._op_lock:
                        await self._connect_locked(state.name)
                except Exception as error:
                    logger.error("重连任务异常：%s", _brief_error(error), extra={"server": state.name})

    async def _connect_all_locked(self) -> None:
        for name in list(self._states):
            await self._connect_locked(name)

    # ---------- 连接 / 断开 ----------

    async def _connect_locked(self, name: str) -> None:
        state = self._states.get(name)
        if state is None:
            return
        await self._disconnect_locked(name, quiet=True)
        if not mcp_config.entry_enabled(state.entry):
            state.status = "disabled"
            state.error = ""
            logger.warning("%s 已停用，不连接", name, extra={"server": name})
            return
        state.status = "connecting"
        timeout = float(state.entry.get("timeout") or DEFAULT_TIMEOUT)
        inner, prefixed = self._build_toolsets(state, timeout)
        # 官方 API 进出连接（等价 async with 的程序化形态）：连接生命周期要跨整个服务期，
        # 不能锁在词法块里，stdlib 为此提供的工具就是 AsyncExitStack
        stack = contextlib.AsyncExitStack()
        entered = False
        try:
            await asyncio.wait_for(stack.enter_async_context(inner), timeout=timeout + 5)
            entered = True
            mcp_tools = await asyncio.wait_for(inner.list_tools(), timeout=timeout)
        except BaseException as error:  # 半开连接也要收尾
            state.status = "failed"
            state.error = _brief_error(error)
            state.tools = []
            state.tool_details = []
            if not entered:
                stack.push_async_exit(inner)  # enter 半途失败（如握手超时）：连接可能已半开，登记退出动作兜底收尸
            try:
                await asyncio.wait_for(stack.aclose(), timeout=5)
            except BaseException:
                pass
            logger.error("%s 连接失败：%s（%s 秒后自动重试，也可在设置里手动重载）",
                         name, state.error, RETRY_INTERVAL, extra={"server": name})
            return
        state.stack = stack
        state.toolset = prefixed
        state.status = "connected"
        state.error = ""
        # 工具名与描述按 GuardedMCPToolset 同款护栏过滤：超长名字的工具模型端拿不到，这里也不展示；
        # 管理面板的「查看工具」看到的清单 = 模型真正拿到的清单
        prefix = str(getattr(prefixed, "prefix", "") or "")
        budget = TOOL_NAME_LIMIT - (len(prefix) + 1)
        names: list[str] = []
        details: list[dict[str, str]] = []
        for tool in mcp_tools:
            if len(tool.name) > budget:
                logger.warning(
                    "工具 %s 名字过长（>%d 字符），已跳过", tool.name, budget, extra={"server": name}
                )
                continue
            description = (tool.description or "").strip()
            if len(description) > TOOL_DESC_LIMIT:
                description = description[: TOOL_DESC_LIMIT - 1] + "…"
            full_name = f"{prefix}_{tool.name}"
            names.append(full_name)
            details.append({"name": full_name, "description": description[:TOOL_DESC_DISPLAY_LIMIT]})
        state.tools = names
        state.tool_details = details
        transport_label = "stdio 子进程" if state.transport == "stdio" else "流式 HTTP"
        logger.info("%s 已连接（%s），发现 %d 个工具", name, transport_label, len(mcp_tools), extra={"server": name})
        for item in details:
            description = item["description"]
            note = f"—— {description[:60]}…" if len(description) > 60 else (f"—— {description}" if description else "")
            logger.info(f"工具注册：{item['name']} {note}".rstrip(), extra={"server": name})

    def _build_toolsets(self, state: ServerState, timeout: float) -> tuple[MCPToolset, AbstractToolset[Any]]:
        entry = state.entry
        used = {other.name: self._prefix_of(other) for other in self._states.values() if other.name != state.name}
        prefix = mcp_config.sanitize_prefix(state.name, {value for value in used.values() if value})
        hook = self._make_call_hook(state.name)
        log_handler = self._make_log_handler(state.name)
        if state.transport == "stdio":
            transport = StdioTransport(
                command=str(entry["command"]).strip(),
                args=list(entry.get("args") or []),
                env=self._stdio_env(entry.get("env") or {}),
                cwd=entry.get("cwd") or None,
            )
            inner: MCPToolset = GuardedMCPToolset(
                transport,
                id=state.name,
                init_timeout=timeout,
                process_tool_call=hook,
                log_handler=log_handler,
            )
        else:
            inner = GuardedMCPToolset(
                str(entry["url"]).strip(),
                id=state.name,
                headers=dict(entry.get("headers") or {}),
                init_timeout=timeout,
                process_tool_call=hook,
                log_handler=log_handler,
            )
        inner.output_prefix_len = len(prefix) + 1
        return inner, inner.prefixed(prefix)

    def _prefix_of(self, state: ServerState) -> str:
        toolset = state.toolset
        prefix = getattr(toolset, "prefix", "") if toolset is not None else ""
        return str(prefix)

    def _stdio_env(self, user_env: dict[str, str]) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items() if key in STDIO_ENV_WHITELIST}
        # MCP stdio 上的 JSON 是 UTF-8。Windows 下 python 子进程接管道默认用系统编码（GBK），
        # 输出中文会把客户端的 UTF-8 解码炸掉（实测 initialize 纯 ASCII 能过、tools/list 带中文必挂）。
        # 默认注入 UTF-8 开关，用户配置里的同名变量可以覆盖。
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.update(user_env)
        return env

    def _make_call_hook(self, server: str):
        """工具调用钩子：谁在什么时候调了什么工具、多久、成败——实时日志的主要内容。"""

        async def process_tool_call(ctx, call_tool, name, args):
            started = time.time()
            preview = json.dumps(args, ensure_ascii=False)[:160]
            logger.info("调用工具 %s（%s）", name, preview, extra={"server": server})
            try:
                result = await asyncio.wait_for(call_tool(name, args), timeout=TOOL_CALL_TIMEOUT)
                logger.info("工具 %s 完成（%.1fs）", name, time.time() - started, extra={"server": server})
                return result
            except asyncio.TimeoutError:
                logger.error("工具 %s 超时（>%d 秒），已取消本次调用", name, TOOL_CALL_TIMEOUT, extra={"server": server})
                raise
            except BaseException as error:
                logger.error("工具 %s 失败（%.1fs）：%s",
                             name, time.time() - started, _brief_error(error), extra={"server": server})
                raise

        return process_tool_call

    def _make_log_handler(self, server: str):
        """转发 MCP 服务自己发来的日志消息（协议里的 logging 能力）。"""

        def log_handler(message) -> None:
            try:
                data = str(message.data)[:200]
                level = str(getattr(message, "level", "") or "info").lower()
                if level not in ("info", "warn", "error", "notice", "debug", "alert", "critical", "emergency"):
                    level = "info"
                if level in ("notice", "debug"):
                    level = "info"
                if level in ("alert", "critical", "emergency"):
                    level = "error"
                {"info": logger.info, "warn": logger.warning, "error": logger.error}[level]("服务端日志：%s", data, extra={"server": server})
            except Exception:
                pass

        return log_handler

    async def _disconnect_locked(self, name: str, quiet: bool = False) -> None:
        state = self._states.get(name)
        if state is None or state.stack is None:
            if state is not None and not quiet:
                logger.info("%s 已断开", name, extra={"server": name})
            return
        try:
            await asyncio.wait_for(state.stack.aclose(), timeout=10)
        except BaseException:
            pass  # 子进程已经死了之类的情况，收尾失败不拦路
        state.stack = None
        state.toolset = None
        state.tools = []
        state.tool_details = []
        if state.status == "connected":
            state.status = "connecting"  # 断开瞬间的中间态，重连或重载会给它定论
        if not quiet:
            logger.info("%s 已断开", name, extra={"server": name})

    # ---------- 管理操作（管理接口调用） ----------

    def _spawn_connect(self, name: str) -> None:
        asyncio.get_running_loop().create_task(self._connect_task(name), name=f"mcp-connect-{name}")

    async def _connect_task(self, name: str) -> None:
        async with self._op_lock:
            await self._connect_locked(name)

    async def add_server(self, name: str, entry: dict[str, Any]) -> str | None:
        """新增服务（写文件 + 内存态），启用的服务自动后台连接。返回错误文案或 None。"""
        async with self._op_lock:
            entries, _ = mcp_config.load_entries()
            if name in entries:
                return "已存在同名服务，换一个名字"
            entries[name] = entry
            mcp_config.save_entries(entries)
            self._states[name] = ServerState(name=name, transport=entry["_transport"], entry=entry)
        logger.info("新增服务 %s（%s），开始连接", name, entry["_transport"], extra={"server": name})
        if mcp_config.entry_enabled(entry):
            self._spawn_connect(name)
        else:
            self._states[name].status = "disabled"
        return None

    async def update_server(self, name: str, changes: dict[str, Any]) -> str | None:
        """改配置（合并进原条目，打码值还原成旧值），按需断开或重连。"""
        async with self._op_lock:
            entries, _ = mcp_config.load_entries()
            if name not in entries:
                return "没有这个服务"
            old = dict(entries[name])
            merged = {key: value for key, value in old.items() if not key.startswith("_")}
            merged.update({key: value for key, value in changes.items() if value is not None})
            merged = mcp_config.unmask_entry(merged, old)
            entry, error = mcp_config.parse_entry(merged)
            if error is not None:
                return error
            entries[name] = entry
            mcp_config.save_entries(entries)
            state = self._states.get(name)
            if state is None:
                self._states[name] = ServerState(name=name, transport=entry["_transport"], entry=entry)
            else:
                state.entry = entry
                state.transport = entry["_transport"]
        logger.info("服务 %s 配置已更新", name, extra={"server": name})
        if not mcp_config.entry_enabled(entry):
            async with self._op_lock:
                await self._disconnect_locked(name, quiet=True)
            state = self._states.get(name)
            if state is not None:
                state.status = "disabled"
                state.error = ""
        else:
            self._spawn_connect(name)
        return None

    async def delete_server(self, name: str) -> bool:
        """删除服务：断开 + 从配置文件移除。返回是否真的删了。"""
        async with self._op_lock:
            await self._disconnect_locked(name, quiet=True)
            entries, _ = mcp_config.load_entries()
            if name not in entries:
                return False
            del entries[name]
            mcp_config.save_entries(entries)
            self._states.pop(name, None)
        logger.info("服务 %s 已删除", name, extra={"server": name})
        return True

    # ---------- 给别人看的 ----------

    def agent_toolsets(self) -> list[AbstractToolset[Any]]:
        """已连接的工具集，Agent 每轮对话带着它们；连接失败/停用的自动排除。"""
        return [state.toolset for state in self._states.values()
                if state.status == "connected" and state.toolset is not None]

    def tool_owner(self, full_name: str) -> str | None:
        """按前缀判断一个工具名属于哪个已连接的 MCP 服务；不是 MCP 工具返回 None。

        前缀在连接时由 _build_toolsets 生成（MCPToolset.prefixed），模型看到的
        工具名是 {prefix}_{原名}；聊天窗口的思考过程靠这个把步骤归到具体服务。
        """
        for state in self._states.values():
            prefix = str(getattr(state.toolset, "prefix", "") or "")
            if prefix and full_name.startswith(f"{prefix}_"):
                return state.name
        return None

    def status(self) -> dict[str, Any]:
        servers = []
        for state in self._states.values():
            item: dict[str, Any] = {
                "name": state.name,
                "transport": state.transport,
                "enabled": mcp_config.entry_enabled(state.entry),
                "status": state.status,
                "error": state.error,
                "tools": state.tools,
                "toolDetails": state.tool_details,
                "toolCount": len(state.tools),
                "timeout": state.entry.get("timeout"),
                "note": state.entry.get("note") or "",
            }
            if state.transport == "stdio":
                item["command"] = state.entry.get("command")
                item["args"] = state.entry.get("args") or []
                item["cwd"] = state.entry.get("cwd") or ""
                item["env"] = mcp_config.mask_entry(state.entry).get("env") or {}
            else:
                item["url"] = state.entry.get("url")
                item["headers"] = mcp_config.mask_entry(state.entry).get("headers") or {}
            servers.append(item)
        return {"configPath": str(mcp_config.config_path()), "servers": servers}

    def logs_since(self, seq: int) -> tuple[list[McpLogLine], int]:
        lines = mcp_log.since(seq)
        return lines, (lines[-1].seq if lines else seq)


# 全局唯一实例：main.py 启动它，agent.py 每轮取工具集，admin 路由做管理
manager = McpManager()
