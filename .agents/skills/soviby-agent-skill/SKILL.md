---
name: soviby-agent-skill
description: soviby-agent-py 的技能（Skill）系统工作流：添加技能（SKILL.md 目录规范）、技能测试与冒烟（接口+SSE 触发断言）、技能相关部署与部署后验证。用户说「添加技能」「加个 skill」「装个技能」「写个 SKILL.md」「技能冒烟」「技能测试」「技能没触发」「read_skill 不调用」「技能部署」「技能脚本跑不了」时使用。技能系统的实现代码规范看 soviby-agent-code，MCP 接入看 soviby-agent-mcp，镜像构建与容器重建看 soviby-agent-deploy。
---

# 技能（Skill）添加与冒烟

## 定位

本项目的技能系统内置于 `app/skills/`（Anthropic Agent Skills 式渐进披露）：系统提示只常驻「名字+描述」清单，模型命中任务后用四个工具干活——`read_skill` 读全文、`read_skill_file` 细读 references、`write_skill_file` 把工作文件写进技能目录、`run_skill_script` 在技能目录里执行 .py 脚本（产物也落这里）。本技能管三件事：**把一个技能加进来**、**证明模型真的会用它（含触发断言）**、**技能相关部署与验证**。

## 铁律

1. 技能目录即一切：`data/skills/<名字>/`（目录名=技能名），`SKILL.md` 必需；frontmatter 只认单行 `name`/`description`（简易解析，多行 YAML 不啃）——解析不出的技能标注 error 不炸扫描。
2. `description` 是模型判断命中的唯一依据：写清「什么任务用、产出什么」；缺失或超 1024 字视为坏技能。清单里每条截 200 字。
3. 添加技能 = 目录放进 `data/skills/` 后重载（面板「重新加载」或 `POST /admin/skills/reload`），毫秒级生效、下一轮提问即用，无需重启；要随镜像分发的技能放 `app/skills/builtin/<名字>/`（首启自动落地，删除记墓碑不复活；当前 builtin 为空——课件包示例已移出仓库，architecture-diagram 作为普通技能放 `data/skills/`）。
4. SSE 冒烟必须逐轮断言服务日志出现「调用 tools --- read_skill」——**done 且回答完整 ≠ 触发了技能**（实测部分话术模型不调用直接干活）；每轮的调用行在轮结束时统一打出（时间戳相同），按轮次内容 grep 不按时间。
5. 改 `app/agent_loop/agent.py` 的流式实现只能用 `agent.iter()`+逐节点流式（`node.stream(run.ctx)`）——`run_stream` 会把第一段文本当最终输出并停止图，模型「先说一句再调工具」时回复只剩那一句；改动后必须用「阅读当前项目画架构图」这类话术验证完整输出（见 pitfalls.md）。
6. 测试技能管理器必须连数据库一起隔离：猴子补 `DATA_DIR` 只隔离技能目录，`app_settings` 走模块级 engine——须重造 `DB_PATH/DATABASE_URL/db_instance/get_unit_work` 并 `init_db()`，否则启停名单写进真实 dev 库。
7. 提交纪律以仓库根 AGENTS.md 为权威；本技能与 references 是文档，不当编码活顺手改。

## 流程总览（添加一个技能）

1. **写技能目录**：`SKILL.md`（frontmatter + 正文指令）+ 可选 `references/`；规范与反例见 add-skill.md。
2. **放进 `data/skills/` 并重载**：管理员「设置 → 技能」分页看列表——无 error、描述正确、文件数符合预期。
3. **直测**（改了 manager 或怀疑解析时）：`uv run python .agents/skills/soviby-agent-skill/scripts/skill_direct_test.py`（临时目录+临时库，54 项）。
4. **冒烟**：3110/3112 起服务 → `scripts/skill_smoke.py`（接口 + SSE 触发）→ 服务日志逐轮断言 read_skill；姿势见 testing.md。
5. **浏览器**：技能分页看卡片（文件数/描述/启停状态）、查看文件展开、启停往返。
6. **部署**：改了 `app/` 代码才重建镜像（上下文必须含 `app/skills/` 代码包！）；部署后验证清单见 deploy.md。

## 参考

- [references/add-skill.md](references/add-skill.md) —— 技能目录规范、frontmatter 写法、让模型写文件/跑脚本的指令写法、内置机制（添加前看）
- [references/testing.md](references/testing.md) —— 直测/接口/SSE 触发断言/可靠性验证（测试时看）
- [references/deploy.md](references/deploy.md) —— 构建上下文与部署后技能验证清单（部署时看）
- [references/pitfalls.md](references/pitfalls.md) —— run_stream 截断、触发不调用、库污染等已知坑（排障时看）
