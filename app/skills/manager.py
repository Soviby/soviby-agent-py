"""技能管理器：扫描 data/skills/ 的技能目录，把「可用技能」清单交给系统提示，读取交给模型工具。

工作方式（渐进披露，Anthropic Agent Skills 同款思路）：
1. 启动时把内置示例（builtin/ 目录，随代码进镜像）落地到 data/skills/：同名跳过，管理员删过的不再落地；
2. 扫描 data/skills/ 的一级子目录：目录名 = 技能名，SKILL.md 必需，
   frontmatter 只认 name/description 两个单行键（简易解析，不引入 YAML 依赖），其余键忽略；
3. 每轮对话 agent_loop 取 prompt_lines() 拼进系统提示（一行一个名字+描述，很便宜）；
   模型判断任务命中后调 read_skill 读正文，指令里指向 references/ 等细分文档时用 read_skill_file 细读；
4. 停用名单存 app_settings 表（disabled_skills），目录即真相：重载重扫即时生效，
   删除内置技能记入 removed_builtins 名单，之后重启不再落地。

安全边界：读取工具的路径 resolve 后必须留在该技能目录内（防 .. 穿越），只读文本后缀，
正文与文件读取都有体量上限；技能内容等于管理员放进来的指令（提示注入面），
添加技能 = 把目录放到服务器 data/skills/ 下再重载，管理接口全部挂 current_admin。
"""

import asyncio
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.db.database import DATA_DIR
from app.services import appsettings

# 技能目录：运行时数据统一放 data/（与 data/agent.sqlite、data/mcp/ 同级）
SKILLS_DIRNAME = "skills"

# 模型端护栏：超长的清单/描述/正文会挤爆上下文或被模型接口拒绝，宁可截断也不炸对话
MAX_SKILLS = 64  # 系统提示清单最多列多少个技能
DESC_LIMIT = 1024  # description 存储上限（超长截断，与 MCP 工具描述同理念）
DESC_PROMPT_LIMIT = 200  # 清单里每条描述的长度（模型判断命中够用了）
SKILL_BODY_LIMIT = 16000  # read_skill 返回正文的字符上限
FILE_BODY_LIMIT = 30000  # read_skill_file 返回内容的字符上限

# read_skill_file 只读这些文本后缀（二进制读出来是乱码，没有意义还费 token）
TEXT_SUFFIXES = frozenset({
    ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".csv",
    ".py", ".sh", ".js", ".ts", ".html", ".css", ".xml",
})

# 内置示例技能随代码分发（进镜像）：app/skills/builtin/<name>/ 完整技能目录
BUILTIN_DIR = Path(__file__).parent / "builtin"
BUILTIN_NAMES = frozenset(
    item.name for item in BUILTIN_DIR.iterdir() if item.is_dir()
) if BUILTIN_DIR.is_dir() else frozenset()

logger = logging.getLogger(__name__)  # app.skills.* 的日志同进管理面板缓冲（见 app/mcp/log.py）


@dataclass
class SkillState:
    name: str
    path: Path
    description: str = ""
    enabled: bool = True
    error: str = ""  # 非空 = 这个技能坏了（缺文件/缺描述）；面板如实标注，模型侧返回文案
    files: list[str] = field(default_factory=list)  # 相对路径（/ 分隔，排好序）
    size_bytes: int = 0
    body_chars: int = 0  # SKILL.md 的字符数


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """剥掉 SKILL.md 开头的 frontmatter，返回 (键值对, 正文)。

    简易解析：只要 --- 包住、每行一个「key: value」的单行键；遇到多行 YAML 等复杂写法
    就返回空表（技能会被标注为坏技能并写明原因，而不是解析炸掉）。
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    meta: dict[str, str] = {}
    for raw in lines[1:end]:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            return {}, text  # 复杂结构（多行值、列表……）不硬啃
        key, _, value = line.partition(":")
        meta[key.strip().lower()] = value.strip().strip("'\"")
    return meta, "\n".join(lines[end + 1:])


def load_skill(path: Path) -> SkillState:
    """读一个技能目录：统计文件、解析 SKILL.md。解析不出来时 error 里写清原因。"""
    name = path.name
    files = sorted(
        str(item.relative_to(path)).replace("\\", "/")
        for item in path.rglob("*") if item.is_file()
        # 跑技能脚本会留下字节码缓存，不算技能文件（清单/体量/提示都不该看到它）
        and "__pycache__" not in item.parts and item.suffix != ".pyc"
    )
    size = sum((path / item).stat().st_size for item in files)
    skill_md = path / "SKILL.md"
    if not skill_md.is_file():
        return SkillState(name=name, path=path, error="缺少 SKILL.md", files=files, size_bytes=size)
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return SkillState(name=name, path=path, error=f"SKILL.md 读不了：{exc}", files=files, size_bytes=size)
    meta, _ = parse_frontmatter(text)
    description = meta.get("description", "").strip()
    error = ""
    if not meta:
        error = "SKILL.md 开头没有 frontmatter（--- 包住的 name/description）"
    elif not description:
        error = "frontmatter 缺少 description（模型靠它判断什么时候用这个技能）"
    elif len(description) > DESC_LIMIT:
        description = description[: DESC_LIMIT - 1] + "…"
    return SkillState(
        name=name, path=path, description=description, error=error,
        files=files, size_bytes=size, body_chars=len(text),
    )


class SkillManager:
    def __init__(self) -> None:
        self._states: dict[str, SkillState] = {}
        self._removed_builtins: set[str] = set()
        self._op_lock = asyncio.Lock()  # 结构性操作（重扫/启停/删除）串行化；读操作不加锁

    # ---------- 生命周期 ----------

    def skills_dir(self) -> Path:
        return DATA_DIR / SKILLS_DIRNAME

    async def start(self) -> None:
        """应用启动时调用：落地内置示例 + 扫描。毫秒级，直接 await 不用丢后台。"""
        await self.reload()

    async def reload(self) -> None:
        """重读名单 → 补落地内置示例 → 重扫目录。目录即真相，改动即时生效。"""
        async with self._op_lock:
            disabled = set(await appsettings.get_str_list(appsettings.KEY_DISABLED_SKILLS))
            self._removed_builtins = set(await appsettings.get_str_list(appsettings.KEY_REMOVED_BUILTINS))
            self._ensure_builtins()
            self._rescan(disabled)

    def _ensure_builtins(self) -> None:
        root = self.skills_dir()
        root.mkdir(parents=True, exist_ok=True)
        if not BUILTIN_DIR.is_dir():  # 内置示例可以为空/不存在：没有就不落地，纯管理员放技能
            return
        # 忽略 __pycache__：compileall 会在 builtin 的 scripts/ 里留下 .pyc，不该跟技能一起落地
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for src in sorted(BUILTIN_DIR.iterdir()):
            if not src.is_dir():
                continue
            dst = root / src.name
            if dst.exists() or src.name in self._removed_builtins:
                continue
            shutil.copytree(src, dst, ignore=ignore)
            logger.info("内置技能已落地：%s（可在面板启停/删除）", src.name)

    def _rescan(self, disabled: set[str]) -> None:
        root = self.skills_dir()
        states: dict[str, SkillState] = {}
        if root.is_dir():
            names = sorted(item.name for item in root.iterdir() if item.is_dir())
            if len(names) > MAX_SKILLS:
                logger.warning("技能数超过上限 %d，只加载前 %d 个，忽略：%s",
                               MAX_SKILLS, MAX_SKILLS, ", ".join(names[MAX_SKILLS:]))
                names = names[:MAX_SKILLS]
            for name in names:
                state = load_skill(root / name)
                state.enabled = name not in disabled
                states[name] = state
        self._states = states
        broken = [name for name, item in states.items() if item.error]
        logger.info(
            "技能扫描完成：%d 个（%s），停用 %d 个%s",
            len(states), ", ".join(states) if states else "无",
            sum(1 for item in states.values() if not item.enabled),
            f"；异常 {len(broken)} 个（{'、'.join(broken)}）" if broken else "",
        )

    def usable(self, name: str) -> tuple[SkillState | None, str]:
        """工具层前置检查（读/写/跑共用）：返回 (状态, 错误文案)，文案非空时状态为 None。"""
        state = self._states.get(name)
        if state is None:
            known = ", ".join(sorted(self._states)) or "无"
            return None, f"没有名为「{name}」的技能。当前可用的技能：{known}。"
        if state.error:
            return None, f"技能 {name} 当前不可用：{state.error}"
        if not state.enabled:
            return None, f"技能 {name} 已被管理员停用。"
        return state, ""

    # ---------- 给系统提示的 ----------

    def prompt_lines(self) -> list[str]:
        """「可用技能」清单：一行一个「- 名字: 描述」。空清单时调用方整段不拼。"""
        lines = []
        for state in self._states.values():
            if state.error or not state.enabled:
                continue
            lines.append(f"- {state.name}: {state.description[:DESC_PROMPT_LIMIT]}")
        return lines

    # ---------- 给模型工具的（只返回字符串，出错返回文案不抛异常） ----------

    def read(self, name: str) -> str:
        state = self._states.get(name)
        if state is None:
            known = ", ".join(sorted(self._states)) or "无"
            return f"没有名为「{name}」的技能。当前可用的技能：{known}。"
        if state.error:
            return f"技能 {name} 当前不可用：{state.error}"
        if not state.enabled:
            return f"技能 {name} 已被管理员停用。"
        try:
            text = (state.path / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"技能 {name} 读取失败：{exc}"
        _, body = parse_frontmatter(text)
        body = body.strip()
        if len(body) > SKILL_BODY_LIMIT:
            body = body[:SKILL_BODY_LIMIT] + f"\n\n（指令过长，已在 {SKILL_BODY_LIMIT} 字符处截断）"
        return f"技能 {name} 的完整指令（SKILL.md）：\n\n{body}"

    def read_file(self, name: str, path: str) -> str:
        state = self._states.get(name)
        if state is None:
            return f"没有名为「{name}」的技能。"
        if state.error:
            return f"技能 {name} 当前不可用：{state.error}"
        if not state.enabled:
            return f"技能 {name} 已被管理员停用。"
        clean = str(path or "").strip().replace("\\", "/")
        if not clean:
            return "path 不能为空，传相对技能目录的文件路径（如 references/spec-format.md）。"
        root = state.path.resolve()
        target = (root / clean).resolve()
        if root not in target.parents:
            return f"路径越出了技能 {name} 的目录，拒绝读取。"
        if not target.is_file():
            hint = ""
            if state.files:
                shown = "、".join(state.files[:8]) + ("…" if len(state.files) > 8 else "")
                hint = f"（该技能带的文件：{shown}）"
            return f"文件不存在：{clean}{hint}"
        suffix = target.suffix.lower()
        if suffix not in TEXT_SUFFIXES:
            return f"只读文本文件（{' '.join(sorted(TEXT_SUFFIXES))}），不读 {suffix or '无后缀'} 这类文件。"
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"读取失败：{exc}"
        if len(text) > FILE_BODY_LIMIT:
            text = text[:FILE_BODY_LIMIT] + f"\n\n（文件过大，已在 {FILE_BODY_LIMIT} 字符处截断）"
        return f"技能 {name} 的文件 {clean}：\n\n{text}"

    # ---------- 管理操作（管理接口调用） ----------

    async def set_enabled(self, name: str, enabled: bool) -> str | None:
        """启停：写 app_settings 名单 + 改内存态，下一轮提问清单即变。返回错误文案或 None。"""
        async with self._op_lock:
            if name not in self._states:
                return "没有这个技能"
            disabled = set(await appsettings.get_str_list(appsettings.KEY_DISABLED_SKILLS))
            if enabled:
                disabled.discard(name)
            else:
                disabled.add(name)
            await appsettings.set_str_list(appsettings.KEY_DISABLED_SKILLS, sorted(disabled))
            self._states[name].enabled = enabled
        logger.info("技能 %s 已%s", name, "启用" if enabled else "停用")
        return None

    async def delete(self, name: str) -> str | None:
        """删除技能目录。内置技能删了记一笔（removed_builtins），之后重启不再落地。"""
        async with self._op_lock:
            state = self._states.get(name)
            if state is None:
                return "没有这个技能"
            try:
                shutil.rmtree(state.path)
            except OSError as exc:
                return f"删除失败：{exc}"
            self._states.pop(name, None)
            if name in BUILTIN_NAMES:
                self._removed_builtins.add(name)
                await appsettings.set_str_list(
                    appsettings.KEY_REMOVED_BUILTINS, sorted(self._removed_builtins)
                )
                disabled = set(await appsettings.get_str_list(appsettings.KEY_DISABLED_SKILLS))
                disabled.discard(name)
                await appsettings.set_str_list(appsettings.KEY_DISABLED_SKILLS, sorted(disabled))
        logger.info("技能 %s 已删除%s", name, "（内置，之后不再自动落地）" if name in BUILTIN_NAMES else "")
        return None

    # ---------- 给管理接口的 ----------

    def status(self) -> dict[str, Any]:
        skills = []
        for state in self._states.values():
            skills.append({
                "name": state.name,
                "description": state.description,
                "enabled": state.enabled,
                "builtin": state.name in BUILTIN_NAMES,
                "error": state.error,
                "fileCount": len(state.files),
                "sizeBytes": state.size_bytes,
                "bodyChars": state.body_chars,
                "files": state.files,
            })
        return {"skillsDir": str(self.skills_dir()), "skills": skills}


# 全局唯一实例：main.py 启动时扫描，prompt 组装每轮取清单，admin 路由做管理
manager = SkillManager()
