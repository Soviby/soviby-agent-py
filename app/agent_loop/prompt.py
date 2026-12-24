"""系统提示词组装：人设来自配置（.env 的 SYSTEM_PROMPT），「可用技能」清单来自技能管理器。

以前是一个常量 SYSTEM_PROMPT；改成函数是因为技能清单会变（启停/删除/重载），
agent 每轮新建 Agent 实例时现取一次，改动下一轮提问就生效，不用重启。
"""

from app.config import get_settings
from app.skills.manager import manager as skill_manager

# 清单段落：没有启用技能时整段不出现，提示词与配置里写的一字不差。
# 措辞要点：锚定「技能」术语（用户说"用技能"指的就是这些）、强制先读后做（只声明意图不调用是实测踩过的坑）
_SKILL_SECTION = (
    "\n\n## 可用技能\n"
    "你可以使用以下技能（skill）。只要任务与某个技能的描述相关——无论用户有没有提到\"技能\"这个词——"
    "都必须先调用 read_skill 读取该技能的完整指令，再严格按指令行动；"
    "不要只说一句\"我先读取技能\"就停止，也不要不读指令直接动手做任务：\n"
)


def get_system_prompt() -> str:
    base = get_settings().system_prompt
    lines = skill_manager.prompt_lines()
    if not lines:
        return base
    return base + _SKILL_SECTION + "\n".join(lines)
