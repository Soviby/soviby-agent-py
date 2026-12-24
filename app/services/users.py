"""登录。按 fastapi-users 的完整示例：Bearer 传令牌，JWT 签发。"""

import logging
import logging
import uuid

from fastapi import Depends, HTTPException, Request
from fastapi_users import BaseUserManager, FastAPIUsers, UUIDIDMixin, models
from fastapi_users.authentication import AuthenticationBackend, BearerTransport, JWTStrategy
from fastapi_users.db import SQLAlchemyUserDatabase
from fastapi_users.exceptions import InvalidPasswordException

from app.config import get_settings
from app.db import User, get_user_db

logger = logging.getLogger(__name__)

SECRET = get_settings().auth_secret


class UserManager(UUIDIDMixin, BaseUserManager[User, uuid.UUID]):
    reset_password_token_secret = SECRET
    verification_token_secret = SECRET

    async def on_after_register(self, user: User, request: Request | None = None):
        logger.info("用户 %s 注册", user.id)

    async def on_after_forgot_password(self, user: User, token: str, request: Request | None = None):
        logger.info("用户 %s 申请重置密码。重置令牌：%s", user.id, token)

    async def on_after_request_verify(self, user: User, token: str, request: Request | None = None):
        logger.info("用户 %s 申请验证邮箱。验证令牌：%s", user.id, token)

    async def validate_password(self, password: str, user: object) -> None:
        if len(password) < 8:
            raise InvalidPasswordException(reason="PASSWORD_TOO_SHORT")
        if len(password) > 128:
            raise InvalidPasswordException(reason="PASSWORD_TOO_LONG")


async def get_user_manager(user_db: SQLAlchemyUserDatabase = Depends(get_user_db)):
    yield UserManager(user_db)


bearer_transport = BearerTransport(tokenUrl="auth/jwt/login")


# 「记住这台设备」的登录签 30 天长令牌；没勾的登录走下面的 get_jwt_strategy（1 小时）。
REMEMBER_LIFETIME_SECONDS = 30 * 24 * 3600


def get_remember_jwt_strategy() -> JWTStrategy[models.UP, models.ID]:
    return JWTStrategy(secret=SECRET, lifetime_seconds=REMEMBER_LIFETIME_SECONDS)


def get_jwt_strategy() -> JWTStrategy[models.UP, models.ID]:
    return JWTStrategy(secret=SECRET, lifetime_seconds=3600)


auth_backend = AuthenticationBackend(
    name="jwt",
    transport=bearer_transport,
    get_strategy=get_jwt_strategy,
)

fastapi_users = FastAPIUsers[User, uuid.UUID](get_user_manager, [auth_backend])
current_active_user = fastapi_users.current_user(active=True)


# 管理员判定：邮箱在 settings.admin_emails 名单里就是管理员（名单不区分大小写）。
# 以后要开放更多配置权限，把接口的依赖换成 current_admin 即可（参考 /admin/config）。
async def current_admin(user: User = Depends(current_active_user)) -> User:
    if (user.email or "").lower() not in get_settings().admin_emails:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user
