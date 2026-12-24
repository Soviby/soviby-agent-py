"""聊天记录。一轮进行中的标记只放在这个进程里。"""

import json
import uuid
from typing import Any

from sqlalchemy import delete, select

from app.db.database import connect
from app.db.models import Chat, ChatMessage

# 访客账号的上限：1 个会话、5 次对话（对话=用户自己发一条消息）
GUEST_MAX_CHATS = 1
GUEST_MAX_MESSAGES = 5


class Chats:
    def __init__(self) -> None:
        self._running: set[str] = set()

    async def prepare(
        self, user_id: uuid.UUID, chat_id: str | None, guest: bool = False
    ) -> tuple[Chat, bool] | str:
        async with connect() as db:
            if chat_id is None:
                # 访客只允许开一个会话：名下已经有聊天就不再新建
                if guest:
                    existing = (await db.scalars(select(Chat.id).where(Chat.user_id == user_id).limit(1))).first()
                    if existing is not None:
                        return "guest_chat_limit"
                chat = Chat(id=str(uuid.uuid4()), user_id=user_id)
                db.add(chat)
                await db.flush()
                created = True
            else:
                chat = await db.get(Chat, chat_id)
                if chat is None:
                    return "missing"
                if chat.user_id != user_id:
                    return "forbidden"
                created = False
                if chat.id in self._running:
                    return "busy"
            self._running.add(chat.id)
            db.expunge(chat)
            return chat, created

    def release(self, chat_id: str) -> None:
        self._running.discard(chat_id)

    async def for_user(self, user_id: uuid.UUID) -> list[dict[str, str]]:
        # 外部可以用async with来接 as就是断言 __aexit__ yield 出让是要有归还的 async with 的代码块节数就是归还的时刻
        async with connect() as db:
            # 执行查询
            # chatidxxxx  用户的问题
            rows = (await db.scalars(select(Chat).where(Chat.user_id == user_id).order_by(Chat.created_at))).all()
            items = []
            for chat in rows:
                bodies = (
                    await db.scalars(
                        select(ChatMessage.body).where(ChatMessage.chat_id == chat.id).order_by(ChatMessage.id)
                    )
                ).all()
                preview = ""
                for body in bodies:
                    message = json.loads(body)
                    if message.get("role") == "user" and isinstance(message.get("content"), str):
                        preview = message["content"]
                        break
                items.append({"id": chat.id, "preview": preview})
            return items

    async def count_user_messages(self, user_id: uuid.UUID) -> int:
        # 访客的对话次数上限用：数名下所有聊天里 role=user 的消息条数
        async with connect() as db:
            bodies = (
                await db.scalars(
                    select(ChatMessage.body)
                    .join(Chat, ChatMessage.chat_id == Chat.id)
                    .where(Chat.user_id == user_id)
                )
            ).all()
        count = 0
        for body in bodies:
            try:
                if json.loads(body).get("role") == "user":
                    count += 1
            except (ValueError, TypeError):
                continue
        return count

    async def append(self, chat_id: str, message: dict[str, Any]) -> None:
        async with connect() as db:
            db.add(ChatMessage(chat_id=chat_id, body=json.dumps(message, ensure_ascii=False)))

    async def load(self, chat_id: str) -> list[dict[str, Any]]:
        async with connect() as db:
            bodies = (
                await db.scalars(select(ChatMessage.body).where(ChatMessage.chat_id == chat_id).order_by(ChatMessage.id))
            ).all()
        return [json.loads(body) for body in bodies]


    async def owner_id(self, chat_id: str) -> uuid.UUID | None:
        # 历史消息接口用：先确认这个聊天是谁的，别人的聊天不给看
        async with connect() as db:
            chat = await db.get(Chat, chat_id)
            return chat.user_id if chat is not None else None

    async def delete(self, user_id: uuid.UUID, chat_id: str) -> str | None:
        """删除一个聊天及其全部消息。返回 None=成功；其余是给路由的错误标记。"""
        if chat_id in self._running:
            return "busy"  # 这一轮还在生成，等回复完成再删（和发消息的 busy 锁同一份）
        async with connect() as db:
            chat = await db.get(Chat, chat_id)
            if chat is None:
                return "missing"
            if chat.user_id != user_id:
                return "forbidden"
            await db.execute(delete(ChatMessage).where(ChatMessage.chat_id == chat_id))
            await db.delete(chat)
        return None


chats = Chats()
