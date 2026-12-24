# 技能测试与冒烟

「什么时候看」：加了/改了技能或技能系统代码，要证明它真的能用时。

四层由内向外，任何一层失败不进下一层。

## §1 管理器直测（改了 app/skills/ 代码时）

```bash
uv run python .agents/skills/soviby-agent-skill/scripts/skill_direct_test.py
```

54 项：frontmatter 解析、扫描（样本技能自造，不依赖内置落地）、清单、read/read_file（穿越/绝对路径/后缀白名单/不存在）、write_skill_file（新建/覆盖/保留区拒绝/穿越/超长）、run_skill_script（执行/中文输出/超时/非 .py/穿越/停用联动）、坏技能三种、启停即时生效、删除不复活、64 上限。脚本用**临时目录+临时库**，不碰真实 data/ 与 dev 库（隔离姿势见 pitfalls.md §3）。

## §2 接口冒烟

3110（或 PORT=3112 临时覆盖）起服务后：

```bash
uv run python .agents/skills/soviby-agent-skill/scripts/skill_smoke.py \
  --base http://127.0.0.1:3110 \
  --admin-email smoke-admin@gmail.com --admin-password smoke-admin-123 \
  --member-email web-smoke@gmail.com --member-password web-smoke-123
```

21 项：三级权限 401/403/200、列表字段（builtin/fileCount/description/error）、启停往返（含即时生效）、PATCH 空体 400、不存在 404、reload。幂等，结束恢复启停状态。`--skip-sse` 只跑接口；`--skill-name` 指定被测技能。（脚本实际 19 项：带 member 账号跑全量，缺 member 时自动少 3 项权限用例。）

## §3 SSE 触发端到端（核心，证明模型真的会用）

脚本 `--skip-sse` 未跳过时会真调一次模型（需 .env 有效 DEEPSEEK_API_KEY）：

- 默认话术触发 `read_skill`，断言：done 事件到达、token 块 >5、回答 >300 字。
- 画图类话术（走「写文件+跑脚本」链路）额外断言：日志出现 `write_skill_file` 与 `run_skill_script`（build 失败会自我修正再跑，出现两次 write 属正常），产物落盘在 `data/skills/<技能名>/`（如 architecture.excalidraw）。
- **服务日志断言必须单独做**（SSE 客户端看不到工具调用）：

```bash
docker logs soviby-agent-py 2>&1 | grep "调用 tools --- read_skill"
# 本地 dev 看服务进程输出，同样 grep「调用 tools --- read_skill」
```

逐轮断言姿势：每条技能话术一轮，轮结束时该轮全部工具调用行统一打出（时间戳相同）——按「role: user --- <话术>」与「调用 tools --- read_skill」的配对数核对，**done 且回答完整 ≠ 触发了技能**（见 pitfalls.md §2）。

## §4 触发可靠性验证（改了提示词清单段落或换模型后必做）

连发 3 条不同角度的话术，逐轮断言 read_skill：

1. `阅读当前项目画架构图`（自然话术，含「先声明意图再调工具」行为）
2. `用技能帮我画一个登录页面的流程图`（显式说技能——曾实测这条不触发）
3. `帮我画一张系统模块关系图`（隐式话术）

3/3 触发才收工。另跑一条普通话术（如 `帮我查一下上海的天气`）回归：正常串联天气工具、无误触 read_skill。

## §5 浏览器端到端

设置弹窗 →「技能」分页：卡片（启用中、文件数·体量、描述）、查看文件展开/收起、停用→启用往返；对话界面发技能话术看流式完整收尾。390px 窄屏无横向溢出。

## 结果判读

- 接口或直测红：先看 pitfalls.md，修完重跑全层（只跑自己新加的用例不算跑过）。
- SSE 触发失败但接口全绿：十有八九是 pitfalls.md §1/§2（流式截断或清单措辞）。
- 回答完整但日志无 read_skill：提示词清单段落措辞问题（§4 强化文案是当前有效版本，改措辞后必须重跑触发可靠性）。
