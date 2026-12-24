"""项目源码阅读工具：把本仓库自己的源码按需读给模型（只读、白名单、红线拦截）。

背景：模型此前只有 SQL 只读查询与技能目录读写，回答「项目自身代码怎么实现」类
问题（画架构图、排查行为、写文档）时没有依据，只能让用户贴代码。这里给两个只读工具：
- list_project_files：列目录（单层），不知道路径时先列仓库根再逐层往下走；
- read_project_file：读文件全文或按行分段（长文件用 start_line/end_line 分页）。

安全边界（与 app/skills/manager.py 的读取护栏同思路，另加仓库红线）：
- 路径 resolve 后必须留在仓库根内（防 .. 穿越与绝对路径，顺带防符号链接逃逸）；
- 只读文本源码（后缀白名单 + 少数无后缀约定名），二进制读出来是乱码还费 token；
- .env（真实密钥）、*.sqlite/.db（数据库）、data/（运行时数据）、.git/、.venv/
  等敏感与产物路径一律拒绝——阅读工具只认代码，不碰密钥和数据。
"""

from pathlib import Path
from typing import Annotated

from pydantic import Field

from app.tools.registry import tools

# 仓库根：app/tools/project_source.py 往上两级（与 app/db/database.py 定位 data/ 同款）。
# Docker 里即 /app，读到的就是随镜像分发的部署源码。
PROJECT_ROOT = Path(__file__).resolve().parents[2]

BODY_CHAR_LIMIT = 30000  # read_project_file 单次返回的字符上限（与技能文件读取同量级）
MAX_LIST_ENTRIES = 200  # 目录列表单层条目上限，超出提示模型换更深的子目录

# 只读这些文本后缀（与 app/skills/manager.py 的 TEXT_SUFFIXES 同一思路）
_TEXT_SUFFIXES = frozenset({
    ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".csv",
    ".py", ".sh", ".js", ".ts", ".html", ".css", ".xml",
})
# 无后缀但约定俗成的文本文件，按精确文件名放行
_EXACT_NAMES = frozenset({"dockerfile", ".gitignore", ".dockerignore", "license"})
# 不开放的目录：版本库、虚拟环境、运行时数据（agent.sqlite 与技能都在 data/ 里）、缓存产物
_DENY_DIRS = frozenset({
    ".git", ".venv", "data", "__pycache__", "node_modules",
    ".pytest_cache", ".mypy_cache", ".ruff_cache",
})


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _clean_rel(path: str, what: str) -> tuple[str, str]:
    """规范化相对路径：返回 (清理后的相对路径, 错误文案)。clean 为空表示仓库根本身。"""
    clean = str(path or "").strip().replace("\\", "/").lstrip("/")
    if clean in (".", "./"):
        clean = ""
    if ".." in clean.split("/"):
        return "", f"{what} 不能包含 ..（越出仓库根，拒绝操作）。"
    return clean, ""


def _contained(root: Path, target: Path) -> bool:
    """resolve 后的目标必须还在仓库根里（等于根或以根为祖先）。"""
    return target == root or root in target.parents


def _deny_reason(clean: str) -> str | None:
    """红线与产物拦截：返回拒绝文案，None 表示放行。clean 是 / 分隔的相对路径。"""
    parts = [p for p in clean.split("/") if p]
    for seg in parts[:-1]:
        if seg.lower() in _DENY_DIRS:
            return f"{seg}/ 是受保护目录（运行数据/依赖/版本库），不开放读取。"
    name = parts[-1].lower() if parts else ""
    if name.startswith(".env"):
        return ".env 存放真实密钥，按仓库红线永不读取。"
    if ".sqlite" in name or name.endswith((".db", ".pyc", ".pyo")):
        return f"{name} 是数据库/字节码等二进制文件，不读。"
    return None


@tools.action(
    "读取本仓库（就是正在运行的这个助手项目）的源码文件。凡是要依据项目自身真实代码说话的任务——"
    "解释某个模块/函数怎么实现、排查线上行为、画架构图或流程图、写技术文档——先读源码再回答，"
    "绝不凭空编造。path 相对仓库根（如 app/agent_loop/agent.py），不知道路径先用 list_project_files "
    "列目录；大文件用 start_line/end_line 分段读。只读文本源码，"
    ".env、数据库、data/ 等敏感与运行时路径一律拒绝。"
)
def read_project_file(
    path: Annotated[str, Field(description="相对仓库根的文件路径，如 app/main.py")],
    start_line: Annotated[int, Field(description="起始行号（从 1 数），默认 1 从头读")] = 1,
    end_line: Annotated[int | None, Field(description="结束行号（含）；不传则读到末尾或单次上限")] = None,
) -> str:
    clean, err = _clean_rel(path, "path")
    if err:
        return err
    if not clean:
        return "path 不能为空，传相对仓库根的文件路径（如 app/main.py）；不知道路径先用 list_project_files。"
    reason = _deny_reason(clean)
    if reason:
        return reason
    root = PROJECT_ROOT
    target = (root / clean).resolve()
    if not _contained(root, target):
        return "路径越出了仓库根，拒绝读取。"
    if not target.is_file():
        if target.is_dir():
            return f"{clean} 是目录不是文件，用 list_project_files 列它的内容。"
        return f"文件不存在：{clean}（路径不对就先 list_project_files 看看目录里有什么）。"
    if target.suffix.lower() not in _TEXT_SUFFIXES and target.name.lower() not in _EXACT_NAMES:
        return f"只读文本源码（{' '.join(sorted(_TEXT_SUFFIXES))} 及 Dockerfile 等约定文件），不读 {target.suffix or '无后缀'} 这类文件。"
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"读取失败：{exc}"
    lines = text.splitlines()
    total = len(lines)
    if total == 0:
        return f"{clean} 是空文件。"
    start = max(int(start_line or 1), 1)
    if start > total:
        return f"{clean} 共 {total} 行，start_line={start} 超出范围。"
    end = total if end_line is None else min(max(int(end_line), start), total)
    picked = lines[start - 1 : end]
    out: list[str] = []
    used = 0
    cut = False
    for i, line in enumerate(picked):
        if used + len(line) + 1 > BODY_CHAR_LIMIT and out:
            cut = True
            break
        out.append(line)
        used += len(line) + 1
    shown_end = start + len(out) - 1
    head = f"{clean}（共 {total} 行，以下为第 {start}–{shown_end} 行）："
    body = "\n".join(out)
    if cut:
        tail = f"\n\n（已达单次 {BODY_CHAR_LIMIT} 字符上限，后面还有内容；用 start_line={shown_end + 1} 继续读。）"
    elif end < total:
        tail = f"\n\n（按 end_line 读到第 {end} 行，共 {total} 行；用 start_line={end + 1} 继续读。）"
    else:
        tail = ""
    return f"{head}\n\n{body}{tail}"


@tools.action(
    "列出本仓库（正在运行的这个助手项目）某个目录下的文件与子目录，单层、目录在前、带文件大小。"
    "要读项目源码但不知道文件路径时先用它探路：path 相对仓库根（如 app/tools），留空列仓库根；"
    "找到目标文件后用 read_project_file 读取内容。data/、.git/ 等受保护目录会标注不开放。"
)
def list_project_files(
    path: Annotated[str, Field(description="相对仓库根的目录路径，如 app；留空列仓库根")] = "",
) -> str:
    clean, err = _clean_rel(path, "path")
    if err:
        return err
    root = PROJECT_ROOT
    base = (root / clean).resolve() if clean else root
    if not _contained(root, base):
        return "路径越出了仓库根，拒绝列目录。"
    if base.is_file():
        return f"{clean} 是文件不是目录，直接用 read_project_file 读它。"
    if not base.is_dir():
        return f"目录不存在：{clean or '仓库根'}（确认路径，或留空先列仓库根）。"
    try:
        entries = sorted(base.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
    except OSError as exc:
        return f"列目录失败：{exc}"
    if not entries:
        return f"{clean or '仓库根'} 是空目录。"
    rows: list[str] = []
    for item in entries[:MAX_LIST_ENTRIES]:
        if item.is_dir():
            blocked = item.name.lower() in _DENY_DIRS
            rows.append(f"{item.name}/" + ("（受保护，不开放读取）" if blocked else ""))
        else:
            rel = f"{clean}/{item.name}" if clean else item.name
            denied = "，不开放读取" if _deny_reason(rel) else ""
            try:
                size = _human_size(item.stat().st_size)
            except OSError:
                size = "?"
            rows.append(f"{item.name}（{size}{denied}）")
    head = f"{clean or '仓库根'} 下共 {len(entries)} 项："
    tail = "" if len(entries) <= MAX_LIST_ENTRIES else f"\n…（仅显示前 {MAX_LIST_ENTRIES} 项，更细的内容往子目录里列）"
    return head + "\n" + "\n".join(rows) + tail
