# 添加一个技能

「什么时候看」：要给助手加技能、写 SKILL.md、或把一个技能设为内置示例时。

## 目录形态

一个技能 = 一个目录，目录名即技能名（给模型调 `read_skill` 用的名字，建议 ASCII 小写连字符）：

```
data/skills/<skill-name>/
├── SKILL.md            # 必需：frontmatter(name, description) + 正文（给模型的工作指令）
├── references/         # 可选：细分文档，SKILL.md 指引模型用 read_skill_file 按需读
├── scripts/            # 可选：随技能分发的脚本，模型用 run_skill_script 执行（只跑 .py，工作目录=技能目录，产物也落技能目录）
└── assets/             # 可选：主题等资源文件
```

## SKILL.md 写法

```markdown
---
name: my-skill
description: 一两句话写清「什么任务该用、怎么用、产出什么」。这是模型判断命中的唯一依据，
  写具体：触发场景、用户可能的说法、产出形态。缺失或超 1024 字会被判为坏技能。
---

# 技能标题

正文是给模型的工作指令（它调 read_skill 后看到的就是这段）：
- 工作流程按步骤写，可执行、可判断成败；
- 提到细分文档用相对路径 references/xxx.md（模型用 read_skill_file 读）；
- 让模型写工作文件就写「用 write_skill_file 写进本技能目录」，让模型跑脚本就写「用 run_skill_script 执行 scripts/xxx.py」——模型没有写技能目录以外位置的权限；
- 脚本要的第三方依赖（如 pillow）必须在本项目 requirements 里，SKILL.md 里注明；环境没有时写明让模型如实告知用户而不是编造。
```

要点：

- frontmatter 是**简易单行解析**：`---` 包住、每行一个 `key: value`；多行 YAML（列表、`|` 块）解析不出 → 技能标注 error。
- `name` 键会被忽略（技能名=目录名），但写了要与目录一致免得误导人。
- 正文长度实际受 `read_skill` 截 16000 字符限制，日常技能用不到；超长内容拆进 `references/`。

## 添加步骤

1. 目录放进服务器的 `data/skills/`（本地 dev 即仓库根 `data/skills/`；NAS 即挂载的 `data/skills/`）。
2. 重载：管理面板「技能」分页点「重新加载」，或 `POST /admin/skills/reload`（毫秒级，无需重启）。
3. 面板核对：列表出现该技能、无「异常」标注、描述完整、文件数正确；「查看文件」展开核对文件清单。
4. 冒烟触发：见 testing.md（done 完整 + 日志出现 read_skill）。

## 设为内置示例（随镜像分发）

放 `app/skills/builtin/<skill-name>/`（完整目录，含 references/assets）。应用启动时自动 `copytree` 落地到 `data/skills/`：

- 已有同名目录不覆盖；管理员删除内置技能会记 `removed_builtins` 名单（app_settings 表），之后不再落地。
- 落地时忽略 `__pycache__`/`*.pyc`（compileall 会在 scripts/ 里留下它们）。
- 当前内置：无。原内置示例 `architecture-diagram`（画 Excalidraw 架构图，来自课件包）已移出仓库，作为普通技能放 `data/skills/` 使用；内置机制保留，需要随镜像分发新示例时再放回 `app/skills/builtin/`。

## 坏技能自检（面板显示「异常」时）

| 面板 error 文案 | 原因 | 修法 |
|---|---|---|
| 缺少 SKILL.md | 目录里没有 SKILL.md | 补文件 |
| SKILL.md 开头没有 frontmatter | 没有 `---` 包住的头部 | 按上面模板补 |
| frontmatter 缺少 description | 有 frontmatter 但 description 为空 | 补描述 |

启停状态存数据库 `app_settings` 表（`disabled_skills` 名单）；停用的技能不进清单、`read_skill` 返回「已停用」文案。
