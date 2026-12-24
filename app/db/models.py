"""表。列名用蛇形。"""

import uuid
from datetime import datetime, timezone

from fastapi_users.db import SQLAlchemyBaseUserTableUUID
from sqlalchemy import ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass

# class User extends Base
# 一旦你的表继承了 SQLAlchemy 的这个 class 那么他就会自动记录你的这些表现到 metadata 里去
# 每个 class 就是一张数据库的表， migrate 显示去注入到数据库里去
# 一张一张的表在初始化的时候全部记录到了 base.metadata里
class User(SQLAlchemyBaseUserTableUUID, Base):
    # name：显示名，管理员在设置里改；没设就是 None，前端回退显示邮箱
    name: Mapped[str | None] = mapped_column(default=None)
    # is_guest：访客账号（登录页点「访客进入」自动创建），限 1 个会话、5 次对话
    is_guest: Mapped[bool] = mapped_column(default=False, server_default="0")


class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id"))
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.id"))
    body: Mapped[str]


class AppSetting(Base):
    # 运行时可改的系统开关（注册开关、访客开关），一行一个 key-value
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]
