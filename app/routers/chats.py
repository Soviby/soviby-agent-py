"""聊天接口。响应是 SSE：chat → token（文本增量）→ step（思考过程步骤）→ done，失败是 error。"""

import asyncio
import json
import logging

from fastapi import Depends
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart

from app.agent_loop.agent import Agent
from app.db.models import User
from app.services.chats import GUEST_MAX_MESSAGES, chats as chat_service
from app.services.greeting import build_intro
from app.services.users import current_active_user

logger = logging.getLogger(__name__)

# 流空闲超时：超过这么多秒没有新 token/step 就判这轮挂死，发 error 收尾。
# 兜住一切无界等待：模型 API 挂起。第一道防线是 llm.py 的 60s 请求空闲超时。MCP 工具挂起
# 。第一道防线是 manager 的 60s 工具调用超时。技能子进程挂死。上限必须盖过 run_skill_script
# 的 120 秒超时上限，再留长尾开销余量。
CHUNK_IDLE_TIMEOUT = 180


class MessageIn(BaseModel):
    text: str


def _sse(event: str, data: dict) -> str:
    # 就是我们要告诉前端或者客户端本次请求是一个 sse 不会直接关闭， 会开启长连接
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# 获取历史记录
async def _history(chat_id: str) -> list[ModelMessage]:
    messages: list[ModelMessage] = []
    for item in await chat_service.load(chat_id):
        if item.get("kind") == "intro":
            continue  # 欢迎语只给人看，不进模型上下文
        content = item.get("content")
        if not isinstance(content, str):
            continue
        if item.get("role") == "user":
            messages.append(ModelRequest(parts=[UserPromptPart(content=content)]))
        elif item.get("role") == "assistant":
            messages.append(ModelResponse(parts=[TextPart(content=content)]))
    return messages


# routers作为一个 controller 路由层 他只管进入的请求怎么分发 分给谁， 他不管具体的业务实现， 具体的业务实现在 services 里 解耦
async def chats(user: User = Depends(current_active_user)):
    items = await chat_service.for_user(user.id)
    logger.info("用户 %s 查看聊天，共 %d 个", user.id, len(items))
    return {"chats": items}


async def new_message(body: MessageIn, user: User = Depends(current_active_user)):
    return await _message(user, body.text, None) #_一般代表的是内部 api 不会对外提供 这是行业内的通用写法


# 在之前的窗口里聊天吧
async def continue_message(chat_id: str, body: MessageIn, user: User = Depends(current_active_user)):
    return await _message(user, body.text, chat_id)


# 重开对话时把更早的记录吐回给客户端。同一个路径：POST 是发消息，GET 是拉历史
async def chat_history(chat_id: str, user: User = Depends(current_active_user)):
    owner = await chat_service.owner_id(chat_id)
    if owner is None:
        return JSONResponse({"error": "没有这个聊天"}, status_code=404)
    if owner != user.id:
        return JSONResponse({"error": "这个聊天不属于当前用户"}, status_code=403)
    messages = []
    for item in await chat_service.load(chat_id):
        if item.get("role") not in ("user", "assistant"):
            continue
        content = item.get("content")
        if not isinstance(content, str) or content == "":
            continue
        messages.append({"role": item["role"], "content": content})
    return {"chatId": chat_id, "messages": messages}


# 删除一个聊天（连同里面的全部消息）。同一路径 POST 是发消息、GET 是拉历史、DELETE 是删
async def chat_delete(chat_id: str, user: User = Depends(current_active_user)):
    error = await chat_service.delete(user.id, chat_id)
    if error == "missing":
        return JSONResponse({"error": "没有这个聊天"}, status_code=404)
    if error == "forbidden":
        return JSONResponse({"error": "这个聊天不属于当前用户"}, status_code=403)
    if error is not None:  # busy：这一轮还在生成
        return JSONResponse({"error": "这一轮还没结束，回复完成后再删"}, status_code=409)
    logger.info("用户 %s 删除聊天 %s", user.id, chat_id)
    return {"deleted": chat_id}


async def chat_intro(user: User = Depends(current_active_user)):
    # 新会话欢迎语：前端在「新聊天」空屏先渲染这条自我介绍 + 能力清单（与落库的是同一份组装逻辑）
    try:
        return {"intro": build_intro()}
    except Exception as error:
        logger.warning("欢迎语组装失败：%s", error)
        return {"intro": ""}


async def _message(user: User, text: str, chat_id: str | None):
    # 防御性写法
    if text == "":
        return JSONResponse({"error": "缺少 text"}, status_code=400)
    # 访客限制：总共最多 5 次对话（数的是自己发过的消息条数）
    if user.is_guest:
        used = await chat_service.count_user_messages(user.id)
        if used >= GUEST_MAX_MESSAGES:
            logger.info("访客 %s 已达对话上限（已发 %d 次）", user.id, used)
            return JSONResponse({"error": "访客最多进行 5 次对话，注册账号后可以继续"}, status_code=403)
    prepared = await chat_service.prepare(user.id, chat_id, guest=bool(user.is_guest))
    if prepared == "forbidden":
        return JSONResponse({"error": "这个聊天不属于当前用户"}, status_code=403)
    if prepared == "busy":
        return JSONResponse({"error": "这一轮还没结束"}, status_code=409)
    if prepared == "missing":
        return JSONResponse({"error": "没有这个聊天"}, status_code=404)
    if prepared == "guest_chat_limit":
        return JSONResponse({"error": "访客最多创建 1 个会话，请继续在已有会话里聊"}, status_code=403)
    chat, created = prepared
    if created:
        logger.info("用户 %s 创建聊天 %s", user.id, chat.id)
    logger.info("用户 %s 聊天 %s 收到消息：%s", user.id, chat.id, text)

    async def events():
        yield _sse("chat", {"chatId": chat.id}) #又让出了_sse 让出的就是对客户端和前端的sse 声明

        try:
            if created:
                # 新会话的第一条消息是助手欢迎语（自我介绍 + 可用能力清单），只给人看、不进模型上下文
                try:
                    intro = build_intro()
                except Exception as intro_error:
                    intro = ""
                    logger.warning("欢迎语组装失败，本会话 %s 跳过：%s", chat.id, intro_error)
                if intro:
                    await chat_service.append(chat.id, {"role": "assistant", "kind": "intro", "content": intro})
            await chat_service.append(chat.id, {"role": "user", "content": text})
            history = await _history(chat.id)
            # class  text就是用户的问题。模型每吐一块就推一条 token
            parts: list[str] = []
            # 内部会在每次 delta 的时候 yield async with
            # for in  yield的节点 for in 他只能用于生成器上面
            # for in arrary for in str 没错 确实都是生成 而是 array 和 str 上具备迭代接口 __iterater 函数
            # 今天
            # 天气
            # 不错
            # 生成器 for in  yield
            # 逐个事件带空闲看门狗地等：正常流每秒都有产出，只有挂死的轮次才会等到超时。
            # 。async for 自身没法设超时。wait_for 超时会取消 __anext__，生成器在其内部
            # await 点收到取消，走 async with 的清理路径。
            stream = Agent(text).stream(history[:-1])
            while True:
                try:
                    chunk = await asyncio.wait_for(stream.__anext__(), timeout=CHUNK_IDLE_TIMEOUT)
                except StopAsyncIteration:
                    break
                # chunk 有两种：文本增量走原来的 token 事件；工具的调用/返回是思考过程，走 step 事件
                if chunk.get("type") == "text":
                    parts.append(chunk["text"])
                    yield _sse("token", {"text": chunk["text"]})
                else:
                    yield _sse("step", chunk)
            answer = "".join(parts)
            # llm的答复 推入数据库里
            await chat_service.append(chat.id, {"role": "assistant", "content": answer})
            yield _sse("done", {"text": answer})
            logger.info("用户 %s 聊天 %s 本轮结束", user.id, chat.id)
        except asyncio.TimeoutError:
            message = f"本轮等待超时。超过 {CHUNK_IDLE_TIMEOUT} 秒没有新内容。请重试或换个问法"
            yield _sse("error", {"message": message})
            logger.warning("用户 %s 聊天 %s 本轮超时", user.id, chat.id)
        except Exception as error:
            message = str(error) or "本轮失败"
            yield _sse("error", {"message": message})
            logger.warning("用户 %s 聊天 %s 本轮失败：%s", user.id, chat.id, message)
        finally:
            chat_service.release(chat.id)

    # 类 拿到 sse 的声明直接返回给客户端
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
