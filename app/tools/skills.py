"""技能工具：把技能的指令、文件与脚本按需交给模型（渐进披露 + 受控执行）。

清单（名字+描述）常驻系统提示（见 app/skills/manager.py），模型判断任务命中后：
先 read_skill 拿完整指令，指令里指向的细分文档（references/…）用 read_skill_file 细读；
需要落盘工作文件（如 diagram.json）用 write_skill_file 写进技能目录；
指令让跑脚本（如 scripts/build.py）时用 run_skill_script 在技能目录里执行。

安全边界（与 manager 的读取护栏同一思路）：
- 写与跑的路径都 resolve 后必须留在该技能目录内（防 .. 穿越与绝对路径）；
- SKILL.md 与 references/、scripts/、assets/ 是技能自身文件，模型只读不可写，
  防止模型（或技能文档里的提示注入）篡改技能指令本身；
- 脚本只跑 .py，超时有上限、输出截断，子进程注入 UTF-8 环境变量防 Windows GBK 乱码
  （与 app/mcp/manager.py 给 stdio 子进程的做法同款）；
- run_skill_script 用 asyncio.to_thread 包同步 subprocess：pydantic-ai 的工具跑在
  事件循环里，同步等 60 秒会把整个服务卡死，绝不能直接 subprocess.run。
"""

import asyncio
import os
import shlex
import subprocess
import sys
import time
from typing import Annotated, Any

from pydantic import Field

from app.skills.manager import SkillState, manager as skill_manager
from app.tools.registry import tools

# 写入与执行的护栏上限：超长内容/超时脚本宁可拒绝也不拖垮对话
WRITE_BODY_LIMIT = 200_000  # write_skill_file 单次写入的字符上限
RUN_TIMEOUT_DEFAULT = 60  # 默认超时（秒）
RUN_TIMEOUT_MAX = 120  # 超时上限（秒）
RUN_OUTPUT_LIMIT = 8000  # stdout/stderr 各自返回的字符上限

# 技能自身文件：模型不可写（可读）。SKILL.md 是指令本体，其余是管理员随技能放的资产
_RESERVED_TOP = "skill.md"
_RESERVED_DIRS = ("references/", "scripts/", "assets/")


def _clip(text: str, limit: int, what: str) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…（{what}过长，已截断）"


def _resolve_in_skill(state: SkillState, path: str) -> tuple[str, Any]:
    """规范化相对路径并确认留在技能目录内：返回 (清理后的相对路径, 错误文案)。"""
    clean = str(path or "").strip().replace("\\", "/").lstrip("/")
    if not clean:
        return "", "path 不能为空，传相对技能目录的路径（如 diagram.json）。"
    root = state.path.resolve()
    target = (root / clean).resolve()
    if root not in target.parents:
        return "", f"路径越出了技能 {state.name} 的目录，拒绝操作。"
    return clean, None


@tools.action(
    "读取一个技能的完整指令。当系统提示的「可用技能」清单里有技能匹配当前任务时先调它："
    "name 传技能名，返回该技能 SKILL.md 里的工作流程与规范，之后严格按指令行动；"
    "指令让你查阅技能目录里的细分文档时，再用 read_skill_file 读取。"
)
def read_skill(
    name: Annotated[str, Field(description="技能名，必须是系统提示「可用技能」清单里的名字")],
) -> str:
    return skill_manager.read(name)


@tools.action(
    "读取技能目录里的某个文件（如 references/ 下的细分文档、脚本生成的结果文件）。"
    "先调 read_skill 拿到技能主指令，按指令需要再调这个：name 是技能名，"
    "path 是相对技能目录的文件路径（如 references/spec-format.md）。只读文本文件，路径不能越出该技能目录。"
)
def read_skill_file(
    name: Annotated[str, Field(description="技能名")],
    path: Annotated[str, Field(description="相对技能目录的文件路径，如 references/spec-format.md")],
) -> str:
    return skill_manager.read_file(name, path)


@tools.action(
    "把一个文本文件写进技能目录（工作文件，如 diagram.json、清单、配置）。"
    "技能指令里说「在用户的项目里写 xxx」时，一律写进本技能目录（你没有写其他位置的权限）。"
    "name 是技能名，path 相对技能目录，content 是完整文本内容（UTF-8，20 万字符以内）。"
    "SKILL.md 与 references/、scripts/、assets/ 是技能自身文件，不可写入；"
    "修改自己写过的工作文件时直接整体重写覆盖即可。返回落盘位置。"
)
def write_skill_file(
    name: Annotated[str, Field(description="技能名")],
    path: Annotated[str, Field(description="相对技能目录的文件路径，如 diagram.json")],
    content: Annotated[str, Field(description="要写入的完整文本内容")],
) -> str:
    state, err = skill_manager.usable(name)
    if state is None:
        return err
    clean, err = _resolve_in_skill(state, path)
    if err:
        return err
    low = clean.lower()
    if low == _RESERVED_TOP or low.startswith(_RESERVED_DIRS):
        return f"{clean} 是技能自身文件（SKILL.md、references/、scripts/、assets/ 之下），只能读不能写。"
    if len(content) > WRITE_BODY_LIMIT:
        return f"内容过长（{len(content)} 字符），单次写入上限 {WRITE_BODY_LIMIT} 字符，请拆分或精简。"
    target = state.path.resolve() / clean
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        return f"写入失败：{exc}"
    action = "覆盖旧文件" if existed else "新建"
    return f"已{action}写入 {state.name}/{clean}（{len(content)} 字符）。技能目录：{state.path}"


@tools.action(
    "执行技能目录里的 Python 脚本（如 scripts/build.py）。脚本以技能目录为工作目录运行，"
    "它读写的工作文件（含生成的产物）都落在技能目录里。"
    "name 是技能名，script 是相对技能目录的脚本路径（只跑 .py），"
    "args 是命令行参数字符串（如 \"diagram.json -o architecture.excalidraw\"）。"
    "返回退出码、耗时与 stdout/stderr（超长截断）；退出码非 0 或输出里有 errors/warnings 时，"
    "按提示用 write_skill_file 修正输入文件后重跑。超时默认 60 秒、最长 120 秒。"
)
async def run_skill_script(
    name: Annotated[str, Field(description="技能名")],
    script: Annotated[str, Field(description="相对技能目录的脚本路径，如 scripts/build.py")],
    args: Annotated[str, Field(description="命令行参数字符串，不需要参数时留空")] = "",
    timeout_sec: Annotated[int, Field(description="超时秒数，默认 60，最大 120")] = RUN_TIMEOUT_DEFAULT,
) -> str:
    state, err = skill_manager.usable(name)
    if state is None:
        return err
    clean, err = _resolve_in_skill(state, script)
    if err:
        return err
    if not clean.lower().endswith(".py"):
        return "只执行 .py 脚本。"
    root = state.path.resolve()
    target = root / clean
    if not target.is_file():
        pys = sorted(f for f in state.files if f.endswith(".py"))
        hint = f"（该技能带的脚本：{'、'.join(pys[:8])}）" if pys else ""
        return f"脚本不存在：{clean}{hint}"
    timeout = min(max(int(timeout_sec or RUN_TIMEOUT_DEFAULT), 1), RUN_TIMEOUT_MAX)
    try:
        argv = [sys.executable, str(target), *shlex.split(args)]
    except ValueError as exc:
        return f"args 解析失败：{exc}"
    env = os.environ | {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    started = time.monotonic()
    try:
        # to_thread：事件循环里绝不同步等待子进程，否则整个服务跟着卡住
        proc = await asyncio.to_thread(
            subprocess.run, argv, cwd=str(root), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        took = time.monotonic() - started
        partial = _clip(exc.stdout or "", RUN_OUTPUT_LIMIT, "stdout") if isinstance(exc.stdout, str) else ""
        partial_err = _clip(exc.stderr or "", RUN_OUTPUT_LIMIT, "stderr") if isinstance(exc.stderr, str) else ""
        return (
            f"脚本 {clean} 超时（{took:.1f}s ≥ {timeout}s），已终止。"
            f"已产生的输出：\nstdout:\n{partial or '（无）'}\nstderr:\n{partial_err or '（无）'}"
        )
    except OSError as exc:
        return f"脚本启动失败：{exc}"
    took = time.monotonic() - started
    out = _clip(proc.stdout or "", RUN_OUTPUT_LIMIT, "stdout")
    err_out = _clip(proc.stderr or "", RUN_OUTPUT_LIMIT, "stderr")
    verdict = "成功" if proc.returncode == 0 else "失败"
    return (
        f"脚本 {clean} 执行{verdict}：退出码 {proc.returncode}，耗时 {took:.1f}s。\n"
        f"（工作目录=技能目录，产物文件都落在这里：{state.path}）\n\n"
        f"stdout:\n{out or '（空）'}\n\nstderr:\n{err_out or '（空）'}"
    )
