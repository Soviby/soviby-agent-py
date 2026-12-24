"""账号管理：管理员增删改用户、访客账号的创建。

这里直接写库而绕过 /auth/register 的邮箱可达性校验（内网/离线环境也要能建账号）；
密码哈希和 fastapi-users 用同一套 PasswordHelper，登录验证不受影响。
"""

import secrets
import uuid

from fastapi_users.password import PasswordHelper
from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select

from app.db.database import connect
from app.db.models import Chat, ChatMessage, User

password_helper = PasswordHelper()


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def serialize(item: User) -> dict:
    return {"id": str(item.id), "email": item.email, "name": item.name, "isGuest": bool(item.is_guest)}


async def email_taken(email: str) -> bool:
    async with connect() as db:
        count = await db.scalar(
            select(func.count()).select_from(User).where(func.lower(User.email) == _normalize_email(email))
        )
    return bool(count)


async def create_user(email: str, password: str, name: str | None = None, is_guest: bool = False) -> User:
    user = User(
        email=_normalize_email(email),
        hashed_password=password_helper.hash(password),
        name=name,
        is_guest=is_guest,
    )
    async with connect() as db:
        db.add(user)
        await db.flush()
        db.expunge(user)
    return user


async def create_guest() -> User:
    # 访客账号：随机邮箱 + 随机密码（只发令牌，密码没人需要知道），显示名「访客」
    while True:
        email = f"guest-{secrets.token_hex(4)}@guest.local"
        if not await email_taken(email):
            break
    return await create_user(email, secrets.token_hex(16), name="访客", is_guest=True)


async def list_users() -> list[dict]:
    async with connect() as db:
        rows = (await db.scalars(select(User).order_by(User.email))).all()
    return [serialize(item) for item in rows]


async def update_user(user_id: str, name: str | None = None, password: str | None = None) -> dict | None:
    try:
        key = uuid.UUID(user_id)
    except ValueError:
        return None
    async with connect() as db:
        row = await db.get(User, key)
        if row is None:
            return None
        if name is not None:
            row.name = name
        if password is not None:
            row.hashed_password = password_helper.hash(password)
        result = serialize(row)
    return result


async def delete_user(user_id: str) -> bool:
    # 连带删掉名下的聊天和消息（chat_messages 的外键没配级联，先删子表再删人）
    try:
        key = uuid.UUID(user_id)
    except ValueError:
        return False
    async with connect() as db:
        row = await db.get(User, key)
        if row is None:
            return False
        chat_ids = (await db.scalars(select(Chat.id).where(Chat.user_id == key))).all()
        if chat_ids:
            await db.execute(sql_delete(ChatMessage).where(ChatMessage.chat_id.in_(chat_ids)))
            await db.execute(sql_delete(Chat).where(Chat.id.in_(chat_ids)))
        await db.delete(row)
    return True
