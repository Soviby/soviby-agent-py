#!/usr/bin/env python
"""技能系统直测：扫描/读取/写入/执行/护栏共 45 项，临时目录+临时库隔离，不碰真实 data/ 与 dev 库。

用法（仓库根执行）：
    uv run python .agents/skills/soviby-agent-skill/scripts/skill_direct_test.py

样本技能由测试自造（builtin 已清空，不再依赖内置示例落地）；
隔离姿势（缺一不可，见 references/pitfalls.md §3）：
    - DATA_DIR 指到临时目录（技能目录）；
    - DB_PATH / DATABASE_URL / db_instance / get_unit_work 全部重造（app_settings 走模块级 engine）；
    - init_db() 给临时库建表。
"""

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

TMP = Path(tempfile.mkdtemp(prefix="soviby-skill-test-"))

import app.db.database as database  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

database.DATA_DIR = TMP
database.DB_PATH = TMP / "agent.sqlite"
database.DATABASE_URL = f"sqlite+aiosqlite:///{database.DB_PATH}"
database.db_instance = create_async_engine(database.DATABASE_URL)
database.get_unit_work = async_sessionmaker(database.db_instance, expire_on_commit=False)

from app.db.database import init_db  # noqa: E402
from app.skills.manager import manager, parse_frontmatter  # noqa: E402
from app.tools.skills import run_skill_script, write_skill_file  # noqa: E402

PASS = 0
FAIL = 0

NAME = "demo-arch"


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f" —— {detail}" if detail else ""))


def make_demo_skill(root: Path) -> None:
    """自造样本技能：SKILL.md + references + scripts（可执行样本）+ assets，共 5 个文件。"""
    d = root / NAME
    (d / "references").mkdir(parents=True)
    (d / "scripts").mkdir()
    (d / "assets").mkdir()
    (d / "SKILL.md").write_text(
        "---\nname: demo-arch\ndescription: 直测样本技能：验证扫描/读取/写入/执行全链路\n---\n\n# 样本技能\n正文。\n",
        encoding="utf-8")
    (d / "references" / "rule.md").write_text(
        "# 规则\nspec-format 细则内容，长度足够断言。\n" * 5, encoding="utf-8")
    (d / "assets" / "theme.json").write_text('{"colors": {"ink": "#343a40"}}', encoding="utf-8")
    (d / "scripts" / "echo.py").write_text(
        "import sys\nprint('中文回显正常')\nprint('args:', ' '.join(sys.argv[1:]))\n", encoding="utf-8")
    (d / "scripts" / "slow.py").write_text("import time\ntime.sleep(5)\nprint('done')\n", encoding="utf-8")


def main() -> int:
    asyncio.run(init_db())  # 临时库建表（app_settings 等）

    # ---------- frontmatter 解析 ----------
    meta, body = parse_frontmatter("---\nname: a\ndescription: b\n---\n\n# 正文\n")
    check("frontmatter 正常解析", meta.get("description") == "b" and body.strip().startswith("# 正文"))
    meta2, _ = parse_frontmatter("# 没有 frontmatter\n")
    check("无 frontmatter 返回空表", meta2 == {})
    meta3, _ = parse_frontmatter("---\nname: a\ntags:\n  - x\n---\n正文\n")
    check("多行 YAML 不硬啃", meta3 == {})

    # ---------- 启动扫描（样本技能由测试自造，builtin 已清空） ----------
    asyncio.run(manager.start())
    skills_dir = manager.skills_dir()
    check("技能目录建在临时 data 下", str(skills_dir) == str(TMP / "skills"), str(skills_dir))
    check("无内置技能落地", list(skills_dir.iterdir()) == [], str(list(skills_dir.iterdir())))
    make_demo_skill(skills_dir)
    asyncio.run(manager.reload())
    state = manager._states.get(NAME)
    check("样本技能被扫描进状态", state is not None)
    check("描述解析正确", bool(state and state.description.startswith("直测样本技能")),
          state.description[:40] if state else "")
    check("无 error", bool(state) and state.error == "", state.error if state else "")
    check("文件清单 5 个", bool(state) and len(state.files) == 5, str(state.files if state else ""))
    check("含 scripts/assets/references",
          bool(state) and any(f.startswith("scripts/") for f in state.files)
          and any(f.startswith("assets/") for f in state.files))
    pycache = skills_dir / NAME / "scripts" / "__pycache__"
    pycache.mkdir()
    (pycache / "echo.cpython-312.pyc").write_bytes(b"\x00")
    asyncio.run(manager.reload())
    files_after = manager._states[NAME].files
    check("__pycache__ 不进文件清单", len(files_after) == 5, str(files_after))

    # ---------- 系统提示清单 ----------
    lines = manager.prompt_lines()
    check("清单一行、含名字与描述", len(lines) == 1 and lines[0].startswith("- demo-arch: "), str(lines))

    # ---------- read_skill / read_skill_file ----------
    text = manager.read(NAME)
    check("read 返回正文（剥 frontmatter）",
          text.startswith(f"技能 {NAME} 的完整指令") and "# 样本技能" in text)
    check("read 不含 frontmatter 行", "name: demo-arch" not in text.split("\n")[2])
    text2 = manager.read("不存在的技能")
    check("read 不存在的技能给文案", "没有名为" in text2 and NAME in text2)

    ref = manager.read_file(NAME, "references/rule.md")
    check("read_file 读 references", "spec-format" in ref and len(ref) > 100)
    check("穿越被拒绝", "越出" in manager.read_file(NAME, "../../agent.sqlite"))
    check("反斜杠穿越被拒绝", "越出" in manager.read_file(NAME, "..\\..\\app\\main.py"))
    check("绝对路径被拒绝",
          "越出" in manager.read_file(NAME, "C:/Windows/win.ini")
          or "拒绝" in manager.read_file(NAME, "C:/Windows/win.ini"))
    check("白名单后缀可读（json）", "colors" in manager.read_file(NAME, "assets/theme.json"))
    check("SKILL.md 本身可读", "name:" in manager.read_file(NAME, "SKILL.md"))
    missing = manager.read_file(NAME, "references/不存在.md")
    check("文件不存在给文案含提示", "不存在" in missing)

    # ---------- write_skill_file ----------
    w1 = write_skill_file(NAME, "work/demo.json", '{"title": "测试"}')
    check("写新文件成功（子目录自动建）", "新建" in w1 and "demo-arch/work/demo.json" in w1, w1)
    disk = skills_dir / NAME / "work" / "demo.json"
    check("落盘内容一致", disk.is_file() and disk.read_text(encoding="utf-8") == '{"title": "测试"}')
    w2 = write_skill_file(NAME, "work/demo.json", '{"title": "测试2"}')
    check("覆盖自己写的文件", "覆盖" in w2 and disk.read_text(encoding="utf-8") == '{"title": "测试2"}')
    check("写 SKILL.md 拒绝", "技能自身文件" in write_skill_file(NAME, "SKILL.md", "x"))
    check("写 references/ 拒绝", "技能自身文件" in write_skill_file(NAME, "references/evil.md", "x"))
    check("写 scripts/ 拒绝", "技能自身文件" in write_skill_file(NAME, "scripts/evil.py", "x"))
    check("写 assets/ 拒绝", "技能自身文件" in write_skill_file(NAME, "assets/evil.json", "x"))
    check("穿越写被拒绝", "越出" in write_skill_file(NAME, "../../escape.txt", "x"))
    check("绝对路径写被拒绝", "越出" in write_skill_file(NAME, "C:/Windows/win.ini", "x"))
    check("空 path 拒绝", "不能为空" in write_skill_file(NAME, "", "x"))
    check("超长写入拒绝", "上限" in write_skill_file(NAME, "big.txt", "x" * 200_001))

    # ---------- run_skill_script ----------
    r1 = asyncio.run(run_skill_script(NAME, "scripts/echo.py", "甲 乙 -o out.txt"))
    check("run 脚本成功：退出码 0", "退出码 0" in r1 and "执行成功" in r1, r1[:200])
    check("run 输出含中文与参数", "中文回显正常" in r1 and "甲 乙 -o out.txt" in r1, r1[:300])
    check("run 返回带产物目录", str(skills_dir / NAME) in r1)
    r2 = asyncio.run(run_skill_script(NAME, "scripts/echo.py", "--help"))
    check("run 可重复执行（幂等）", "退出码 0" in r2)
    r3 = asyncio.run(run_skill_script(NAME, "scripts/不存在.py"))
    check("脚本不存在给文案含提示", "不存在" in r3 and "echo.py" in r3)
    r4 = asyncio.run(run_skill_script(NAME, "assets/theme.json"))
    check("非 .py 拒绝", ".py" in r4)
    r5 = asyncio.run(run_skill_script(NAME, "../../escape.py"))
    check("run 穿越被拒绝", "越出" in r5)
    r6 = asyncio.run(run_skill_script(NAME, "scripts/slow.py", "", 1))
    check("超时被终止并带已产生输出", "超时" in r6 and "已终止" in r6, r6[:200])

    # ---------- 坏技能 ----------
    broken = skills_dir / "broken-skill"
    broken.mkdir()
    (broken / "SKILL.md").write_text("# 只有正文没有 frontmatter\n", encoding="utf-8")
    no_desc = skills_dir / "no-desc"
    no_desc.mkdir()
    (no_desc / "SKILL.md").write_text("---\nname: no-desc\n---\n正文\n", encoding="utf-8")
    plain = skills_dir / "plain-dir"
    plain.mkdir()  # 连 SKILL.md 都没有
    asyncio.run(manager.reload())
    check("坏技能进状态且标注 error", manager._states["broken-skill"].error != "")
    check("缺 description 有专门文案", "description" in manager._states["no-desc"].error)
    check("缺 SKILL.md 有专门文案", "缺少 SKILL.md" in manager._states["plain-dir"].error)
    check("坏技能不进提示清单",
          all(all(tag not in line for tag in ("broken-skill", "no-desc", "plain-dir"))
              for line in manager.prompt_lines()))
    check("坏技能 read 给文案", "不可用" in manager.read("broken-skill"))
    check("坏技能 write 拒绝", "不可用" in write_skill_file("broken-skill", "x.txt", "x"))
    check("坏技能 run 拒绝", "不可用" in asyncio.run(run_skill_script("broken-skill", "scripts/echo.py")))

    # ---------- 启停（含 write/run 联动） ----------
    async def toggle_flow():
        await manager.set_enabled(NAME, False)
        w = write_skill_file(NAME, "note.txt", "hi")
        r = await run_skill_script(NAME, "scripts/echo.py")
        empty = manager.prompt_lines() == []
        await manager.set_enabled(NAME, True)
        restored = len(manager.prompt_lines()) == 1
        return w, r, empty, restored

    w, r, empty, restored = asyncio.run(toggle_flow())
    check("停用后清单为空", empty)
    check("停用后 write 拒绝", "停用" in w, w)
    check("停用后 run 拒绝", "停用" in r, r)
    check("重新启用后恢复", restored)

    # ---------- 删除 ----------
    async def delete_flow():
        assert await manager.delete("plain-dir") is None
        assert not (skills_dir / "plain-dir").exists()
        assert await manager.delete(NAME) is None
        assert not (skills_dir / NAME).exists()
        await manager.reload()  # 模拟重启：不再出现（无内置落地）
        assert NAME not in manager._states

    asyncio.run(delete_flow())
    check("删除目录移除 + 重启不复活", True)

    # ---------- MAX_SKILLS 上限 ----------
    for i in range(70):
        d = skills_dir / f"filler-{i:02d}"
        d.mkdir(exist_ok=True)
        (d / "SKILL.md").write_text(
            f"---\nname: filler-{i:02d}\ndescription: 占位{i}\n---\n正文\n", encoding="utf-8")
    asyncio.run(manager.reload())
    check("超过 64 个只加载 64 个", len(manager._states) == 64, str(len(manager._states)))

    print(f"\n直测结果：{PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


code = main()
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(code)
