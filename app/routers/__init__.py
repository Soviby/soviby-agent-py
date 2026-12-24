import logging

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm

# import xxx from xxx
# import xx
# from xxx import xxx
from app.config import get_settings
from app.routers.admin import (
    admin_mcp_logs,
    admin_mcp_reload,
    admin_mcp_server_add,
    admin_mcp_server_delete,
    admin_mcp_server_patch,
    admin_mcp_status,
    admin_skill_delete,
    admin_skill_patch,
    admin_skills,
    admin_skills_reload,
    admin_settings_get,
    admin_settings_put,
    admin_user_create,
    admin_user_delete,
    admin_user_update,
    admin_users,
)
from app.routers.chats import (
    chat_delete,
    chat_history,
    chat_intro,
    chats,
    continue_message,
    new_message,
)
from app.schemas import UserCreate, UserRead, UserUpdate
from app.services import accounts, appsettings
from app.services.users import (
    auth_backend,
    current_active_user,
    current_admin,
    fastapi_users,
    get_jwt_strategy,
    get_remember_jwt_strategy,
    get_user_manager,
)

logger = logging.getLogger(__name__)


# 注册对外路由
def register(app: FastAPI) -> None:
    app.add_api_route("/chats", chats, methods=["GET"]) # 获取用户名下所有的聊天窗口
    app.add_api_route("/chats/intro", chat_intro, methods=["GET"]) # 新会话欢迎语（自我介绍+能力清单，会话创建时同一份落库）
    app.add_api_route("/messages", new_message, methods=["POST"])  # 发送一条消息
    app.add_api_route("/chats/{chat_id}/messages", continue_message, methods=["POST"])
    app.add_api_route("/chats/{chat_id}/messages", chat_history, methods=["GET"]) # 同一路径的 GET：重开对话时拉历史记录 # 在某个已有的窗口里发送消息 恢复消息对吧
    app.add_api_route("/chats/{chat_id}", chat_delete, methods=["DELETE"]) # 删除聊天（连同里面的消息）

    # 登录：和 fastapi-users 默认的 /auth/jwt/login 同路径，这里先注册所以先匹配。
    # 多带一个 remember_me 表单项——勾了「记住这台设备」就签 30 天的令牌，没勾还是 1 小时。
    async def jwt_login(
        request: Request,
        credentials: OAuth2PasswordRequestForm = Depends(),
        remember_me: bool = Form(default=False),
        user_manager=Depends(get_user_manager),
    ):
        user = await user_manager.authenticate(credentials)
        if user is None or not user.is_active:
            raise HTTPException(status_code=400, detail="LOGIN_BAD_CREDENTIALS")
        strategy = get_remember_jwt_strategy() if remember_me else get_jwt_strategy()
        return await auth_backend.login(strategy, user)

    app.add_api_route("/auth/jwt/login", jwt_login, methods=["POST"])

    # 访客进入：不用注册，直接创建一个访客账号并发它的令牌。访客限 1 个会话、5 次对话（chats 服务里管）
    async def guest_login():
        if not await appsettings.guest_enabled():
            return JSONResponse({"detail": "访客入口已关闭"}, status_code=403)
        user = await accounts.create_guest()
        logger.info("访客进入：%s", user.email)
        return await auth_backend.login(get_remember_jwt_strategy(), user)

    app.add_api_route("/auth/guest", guest_login, methods=["POST"])

    # 注册开关：关闭后把 /auth/register 拦下来（不改动 fastapi-users 自己的路由）
    async def guard_register(request: Request, call_next):
        if request.method == "POST" and request.url.path.rstrip("/") == "/auth/register":
            if not await appsettings.registration_open():
                return JSONResponse({"detail": "注册已关闭，请联系管理员"}, status_code=403)
        return await call_next(request)

    app.middleware("http")(guard_register)

    # betterauth fastusers来落地我们的整套用户体系 高效 错误少 你不要给自己找事 职场生存法则 加班 挨骂
    app.include_router(fastapi_users.get_auth_router(auth_backend), prefix="/auth/jwt", tags=["auth"])
    app.include_router(fastapi_users.get_register_router(UserRead, UserCreate), prefix="/auth", tags=["auth"])
    app.include_router(fastapi_users.get_reset_password_router(), prefix="/auth", tags=["auth"])
    app.include_router(fastapi_users.get_verify_router(UserRead), prefix="/auth", tags=["auth"])
    app.include_router(fastapi_users.get_users_router(UserRead, UserUpdate), prefix="/users", tags=["users"])

    # 助手名字和登录页的入口开关。公开接口：登录页加载时就要拿到
    async def app_info() -> dict:
        return {
            "name": get_settings().assistant_name,
            "registrationOpen": await appsettings.registration_open(),
            "guestEnabled": await appsettings.guest_enabled(),
        }

    app.add_api_route("/app/info", app_info, methods=["GET"])

    # 管理员才能读的当前配置。以后的配置权限（改提示词、改名字……）都照这个样子挂在 /admin 下面
    async def admin_config(admin=Depends(current_admin)) -> dict[str, str]:
        settings = get_settings()
        return {"assistantName": settings.assistant_name, "systemPrompt": settings.system_prompt}

    app.add_api_route("/admin/config", admin_config, methods=["GET"])

    # 管理员接口：用户管理（列表/添加/改名改密码/删除）+ 系统开关
    app.add_api_route("/admin/users", admin_users, methods=["GET"])
    app.add_api_route("/admin/users", admin_user_create, methods=["POST"])
    app.add_api_route("/admin/users/{user_id}", admin_user_update, methods=["PATCH"])
    app.add_api_route("/admin/users/{user_id}", admin_user_delete, methods=["DELETE"])
    app.add_api_route("/admin/settings", admin_settings_get, methods=["GET"])
    app.add_api_route("/admin/settings", admin_settings_put, methods=["PUT"])

    # MCP 服务管理：状态/实时日志/增删改/重载（管理员设置面板的 MCP 分页）
    app.add_api_route("/admin/mcp", admin_mcp_status, methods=["GET"])
    app.add_api_route("/admin/mcp/logs", admin_mcp_logs, methods=["GET"])
    app.add_api_route("/admin/mcp/reload", admin_mcp_reload, methods=["POST"])
    app.add_api_route("/admin/mcp/servers", admin_mcp_server_add, methods=["POST"])
    app.add_api_route("/admin/mcp/servers/{name}", admin_mcp_server_patch, methods=["PATCH"])
    app.add_api_route("/admin/mcp/servers/{name}", admin_mcp_server_delete, methods=["DELETE"])

    # 技能管理：列表/启停/删除/重载（管理员设置面板的「技能」分页）
    app.add_api_route("/admin/skills", admin_skills, methods=["GET"])
    app.add_api_route("/admin/skills/reload", admin_skills_reload, methods=["POST"])
    app.add_api_route("/admin/skills/{name}", admin_skill_patch, methods=["PATCH"])
    app.add_api_route("/admin/skills/{name}", admin_skill_delete, methods=["DELETE"])


    # 当前登录用户的身份。role 取值：admin=管理员（邮箱在 ADMIN_EMAILS 名单里）、guest=访客账号、member=普通用户。
    # 客户端顶栏按 role 给每个身份显示对应的 title；name 是管理员设置的显示名，前端优先显示它
    async def me_info(user=Depends(current_active_user)) -> dict:
        email = (user.email or "").lower()
        if user.is_guest:
            role = "guest"
        elif email in get_settings().admin_emails:
            role = "admin"
        else:
            role = "member"
        return {"email": user.email, "role": role, "name": user.name}

    app.add_api_route("/me/info", me_info, methods=["GET"])
