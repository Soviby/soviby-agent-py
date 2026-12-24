"""运行时可改的系统开关，存 app_settings 表。缺省：开放注册、允许访客。

环境变量配置（助手名字、提示词这些）在 config.py；这里只放管理员能在网页上随手改的开关。
"""

import json

from sqlalchemy import select

from app.db.database import connect
from app.db.models import AppSetting

KEY_REGISTRATION_OPEN = "registration_open"
KEY_GUEST_ENABLED = "guest_enabled"
# 技能相关：停用名单 / 已删除的内置技能名单（字符串数组，JSON 存文本）
KEY_DISABLED_SKILLS = "disabled_skills"
KEY_REMOVED_BUILTINS = "removed_builtins"


async def _get_bool(key: str, default: bool) -> bool:
    async with connect() as db:
        row = (await db.scalars(select(AppSetting).where(AppSetting.key == key))).first()
    if row is None:
        return default
    return row.value == "1"


async def _set_bool(key: str, value: bool) -> None:
    async with connect() as db:
        row = (await db.scalars(select(AppSetting).where(AppSetting.key == key))).first()
        if row is None:
            db.add(AppSetting(key=key, value="1" if value else "0"))
        else:
            row.value = "1" if value else "0"


async def registration_open() -> bool:
    return await _get_bool(KEY_REGISTRATION_OPEN, True)


async def set_registration_open(value: bool) -> None:
    await _set_bool(KEY_REGISTRATION_OPEN, value)


async def guest_enabled() -> bool:
    return await _get_bool(KEY_GUEST_ENABLED, True)


async def set_guest_enabled(value: bool) -> None:
    await _set_bool(KEY_GUEST_ENABLED, value)

# ---------- 字符串数组型开关（技能的停用名单 / 已删除内置技能名单） ----------

async def _set_text(key: str, value: str) -> None:
    async with connect() as db:
        row = (await db.scalars(select(AppSetting).where(AppSetting.key == key))).first()
        if row is None:
            db.add(AppSetting(key=key, value=value))
        else:
            row.value = value

async def get_str_list(key: str) -> list[str]:
    """读一个字符串数组的值（JSON 数组存文本）。缺行/坏值都返回空表，不让坏数据炸调用方。"""
    async with connect() as db:
        row = (await db.scalars(select(AppSetting).where(AppSetting.key == key))).first()
    if row is None or not row.value:
        return []
    try:
        data = json.loads(row.value)
    except ValueError:
        return []
    return [str(item) for item in data] if isinstance(data, list) else []

async def set_str_list(key: str, values: list[str]) -> None:
    await _set_text(key, json.dumps(values, ensure_ascii=False))
