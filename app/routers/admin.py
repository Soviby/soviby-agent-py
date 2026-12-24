"""管理员接口：用户管理（增删改查）和系统开关。全部挂 current_admin，非管理员 403。"""

from fastapi import Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import asyncio
import logging

from app.config import get_settings
from app.db.models import User
from app.mcp import config as mcp_config
from app.mcp.manager import manager as mcp_manager
from app.services import accounts, appsettings
from app.services.users import current_admin
from app.skills.manager import manager as skill_manager

logger = logging.getLogger(__name__)


class AdminUserCreate(BaseModel):
    email: str
    password: str
    name: str | None = None


class AdminUserUpdate(BaseModel):
    # 两个都是 None 表示没有要改的东西，直接 400
    name: str | None = None
    password: str | None = None


class AdminSettingsUpdate(BaseModel):
    registrationOpen: bool | None = None
    guestEnabled: bool | None = None


def _role_of(email: str, is_guest: bool) -> str:
    if is_guest:
        return "guest"
    if email.lower() in get_settings().admin_emails:
        return "admin"
    return "member"


async def admin_users(admin: User = Depends(current_admin)):
    items = await accounts.list_users()
    for item in items:
        item["role"] = _role_of(item["email"], item["isGuest"])
    # 访客排在最后，其余按邮箱排
    items.sort(key=lambda item: (item["isGuest"], item["email"]))
    return {"users": items}


async def admin_user_create(body: AdminUserCreate, admin: User = Depends(current_admin)):
    # 管理员建的账号只做基本格式检查，不做邮箱可达性校验（离线内网也要能建号）
    email = body.email.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        return JSONResponse({"detail": "邮箱格式不对"}, status_code=400)
    if len(body.password) < 8:
        return JSONResponse({"detail": "密码太短，至少 8 位"}, status_code=400)
    if len(body.password) > 128:
        return JSONResponse({"detail": "密码太长"}, status_code=400)
    if await accounts.email_taken(email):
        return JSONResponse({"detail": "这个邮箱已经注册过了"}, status_code=400)
    name = (body.name or "").strip()[:40] or None
    user = await accounts.create_user(email, body.password, name=name)
    logger.info("管理员 %s 创建用户 %s", admin.email, email)
    return {"user": accounts.serialize(user)}


async def admin_user_update(user_id: str, body: AdminUserUpdate, admin: User = Depends(current_admin)):
    if body.name is None and body.password is None:
        return JSONResponse({"detail": "没有要改的内容"}, status_code=400)
    name = None
    if body.name is not None:
        name = body.name.strip()[:40]
        if name == "":
            name = None  # 空名称=清除显示名，回退显示邮箱
    if body.password is not None:
        if len(body.password) < 8:
            return JSONResponse({"detail": "密码太短，至少 8 位"}, status_code=400)
        if len(body.password) > 128:
            return JSONResponse({"detail": "密码太长"}, status_code=400)
    result = await accounts.update_user(user_id, name=name, password=body.password)
    if result is None:
        return JSONResponse({"detail": "没有这个用户"}, status_code=404)
    logger.info("管理员 %s 更新用户 %s", admin.email, user_id)
    return {"user": result}


async def admin_user_delete(user_id: str, admin: User = Depends(current_admin)):
    if str(admin.id) == user_id:
        return JSONResponse({"detail": "不能删除自己的账号"}, status_code=400)
    deleted = await accounts.delete_user(user_id)
    if not deleted:
        return JSONResponse({"detail": "没有这个用户"}, status_code=404)
    logger.info("管理员 %s 删除用户 %s", admin.email, user_id)
    return {"ok": True}


async def admin_settings_get(admin: User = Depends(current_admin)):
    return {
        "registrationOpen": await appsettings.registration_open(),
        "guestEnabled": await appsettings.guest_enabled(),
    }


async def admin_settings_put(body: AdminSettingsUpdate, admin: User = Depends(current_admin)):
    if body.registrationOpen is not None:
        await appsettings.set_registration_open(body.registrationOpen)
    if body.guestEnabled is not None:
        await appsettings.set_guest_enabled(body.guestEnabled)
    logger.info("管理员 %s 更新系统开关：registrationOpen=%s guestEnabled=%s",
                admin.email, body.registrationOpen, body.guestEnabled)
    return {
        "registrationOpen": await appsettings.registration_open(),
        "guestEnabled": await appsettings.guest_enabled(),
    }

# ---------- MCP 服务管理（实现在 app/mcp/）：状态 / 实时日志 / 增删改 / 重载 ----------

class McpServerIn(BaseModel):
    name: str
    # stdio 型：command + args/env/cwd；流式 HTTP 型：url + headers。二选一
    command: str | None = None
    args: list[str] | None = None
    env: dict[str, str] | None = None
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] | None = None
    timeout: float | None = None
    enabled: bool | None = None
    note: str | None = None


# 改配置只带要改的字段；env/headers 里的打码值（******）服务端会用旧值还原
class McpServerPatch(BaseModel):
    command: str | None = None
    args: list[str] | None = None
    env: dict[str, str] | None = None
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] | None = None
    timeout: float | None = None
    enabled: bool | None = None
    note: str | None = None


async def admin_mcp_status(admin: User = Depends(current_admin)):
    return mcp_manager.status()


async def admin_mcp_logs(since: int = 0, admin: User = Depends(current_admin)):
    # 前端带着上次读到的 seq 来轮询，只回新行；1.5 秒一次就有实时的效果
    lines, nxt = mcp_manager.logs_since(since)
    return {
        "lines": [
            {"seq": item.seq, "ts": item.ts, "level": item.level, "server": item.server, "message": item.message}
            for item in lines
        ],
        "next": nxt,
    }


async def admin_mcp_reload(admin: User = Depends(current_admin)):
    # 重载是慢活（要逐个重连），丢到后台跑；进度和结果从 /admin/mcp 和日志里看
    asyncio.create_task(mcp_manager.reload())
    logger.info("管理员 %s 触发 MCP 重新加载", admin.email)
    return {"ok": True}


async def admin_mcp_server_add(body: McpServerIn, admin: User = Depends(current_admin)):
    name = body.name.strip()
    if not mcp_config.valid_name(name):
        return JSONResponse({"detail": "服务名不合法：中英文/数字/点/横线/下划线/空格，1~61 字"}, status_code=400)
    entry, error = mcp_config.entry_from_input(
        command=body.command, url=body.url, args=body.args, env=body.env, headers=body.headers,
        cwd=body.cwd, timeout=body.timeout, enabled=body.enabled, note=body.note,
    )
    if error is not None:
        return JSONResponse({"detail": error}, status_code=400)
    error = await mcp_manager.add_server(name, entry)
    if error is not None:
        return JSONResponse({"detail": error}, status_code=400)
    logger.info("管理员 %s 新增 MCP 服务 %s", admin.email, name)
    return {"ok": True}


async def admin_mcp_server_patch(name: str, body: McpServerPatch, admin: User = Depends(current_admin)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        return JSONResponse({"detail": "没有要改的内容"}, status_code=400)
    error = await mcp_manager.update_server(name, changes)
    if error is not None:
        return JSONResponse({"detail": error}, status_code=404 if error == "没有这个服务" else 400)
    logger.info("管理员 %s 更新 MCP 服务 %s", admin.email, name)
    return {"ok": True}


async def admin_mcp_server_delete(name: str, admin: User = Depends(current_admin)):
    deleted = await mcp_manager.delete_server(name)
    if not deleted:
        return JSONResponse({"detail": "没有这个服务"}, status_code=404)
    logger.info("管理员 %s 删除 MCP 服务 %s", admin.email, name)
    return {"ok": True}

# ---------- 技能管理（实现在 app/skills/）：列表 / 启停 / 删除 / 重载 ----------

class AdminSkillPatch(BaseModel):
    enabled: bool | None = None


async def admin_skills(admin: User = Depends(current_admin)):
    return skill_manager.status()


async def admin_skill_patch(name: str, body: AdminSkillPatch, admin: User = Depends(current_admin)):
    if body.enabled is None:
        return JSONResponse({"detail": "没有要改的内容"}, status_code=400)
    error = await skill_manager.set_enabled(name, body.enabled)
    if error is not None:
        return JSONResponse({"detail": error}, status_code=404)
    logger.info("管理员 %s %s技能 %s", admin.email, "启用" if body.enabled else "停用", name)
    return {"ok": True}


async def admin_skill_delete(name: str, admin: User = Depends(current_admin)):
    error = await skill_manager.delete(name)
    if error is not None:
        status = 404 if error == "没有这个技能" else 400
        return JSONResponse({"detail": error}, status_code=status)
    logger.info("管理员 %s 删除技能 %s", admin.email, name)
    return {"ok": True}


async def admin_skills_reload(admin: User = Depends(current_admin)):
    # 扫描是毫秒级，同步做完再返回，前端拿到结果直接刷新列表
    await skill_manager.reload()
    logger.info("管理员 %s 重新加载技能目录", admin.email)
    return skill_manager.status()
