"""新会话欢迎语：把「我是谁 + 现在能用什么」组装成给用户看的一条消息。

清单直接取运行时真相（MCP 已连接服务 / 技能目录），不经过模型生成：
准确（列出来的就是模型真能拿到的）、零 token、毫秒级。前端在「新聊天」空屏先渲染
它（GET /chats/intro），会话真正创建时同一份内容落库为第一条消息（kind=intro）；
_history 不把 intro 喂给模型——欢迎语只给人看，不占对话上下文（见 routers/chats.py）。
内置工具刻意不列（免 Key 工具模型自动调用，无需占欢迎语篇幅）；分区标题用思考过程
面板同款图标：🔌 MCP / 📖 技能（见 ui.js addStep）。
"""

from app.config import get_settings
from app.mcp.manager import manager as mcp_manager
from app.skills.manager import manager as skill_manager

# 给用户看个大概就好：描述压成单行、取第一句、限长（完整描述是写给模型的）
DESC_LIMIT = 80


def _brief(text: str | None) -> str:
    line = " ".join(str(text or "").split())  # 压成单行
    for sep in ("。", "；", ";"):
        head = line.split(sep, 1)[0]
        if head != line:  # 有句读就只取第一句
            line = head
            break
    if len(line) > DESC_LIMIT:
        line = line[: DESC_LIMIT - 1] + "…"
    return line


def _mcp_section() -> str:
    rows = []
    for server in mcp_manager.status().get("servers", []):
        if server.get("status") != "connected":
            continue  # 只列模型真正拿得到的：停用/连接失败的服务不算
        lines = [
            f"- {item.get('name', '')}：{_brief(item.get('description')) or '（无描述）'}"
            for item in server.get("toolDetails") or []
        ]
        if lines:
            rows.append(f"来自「{server.get('name', '')}」：\n" + "\n".join(lines))
    return "🔌 MCP 工具\n" + "\n".join(rows) if rows else ""


def _skill_section() -> str:
    rows = []
    for skill in skill_manager.status().get("skills", []):
        if skill.get("error") or not skill.get("enabled"):
            continue  # 与模型侧同口径：启用且未坏的才算可用
        rows.append(f"- {skill.get('name', '')}：{_brief(skill.get('description')) or '（无描述）'}")
    return "📖 技能\n" + "\n".join(rows) if rows else ""


def build_intro() -> str:
    head = f"你好，我是{get_settings().assistant_name}，一个能调用工具的 AI 助手。"
    sections = [part for part in (_mcp_section(), _skill_section()) if part]
    if not sections:
        return f"{head}直接输入你的问题就能开始，我会按需调用工具帮你。"
    return (
        f"{head}\n\n"
        "这是你的新会话，我当前能用上的能力如下，聊天时我会按需自动调用：\n\n"
        + "\n\n".join(sections)
        + "\n\n直接输入你的问题就能开始。想让我用上面某个能力，明确说出来（比如「用技能画个流程图」）会更稳。"
    )
