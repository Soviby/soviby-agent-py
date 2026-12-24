# 已知坑与排障

「什么时候看」：技能冒烟不过、触发不对、回复被截断、或测试污染了 dev 库时。

## §1 回复被截断成一句话（「我先读取技能说明。」之后没了）

根因：pydantic-ai 2.68 的 `run_stream` 把**第一个匹配 output_type 的文本**当最终输出并停止图（官方 run_stream docstring 明确写了这一语义）。模型「先说一句意图声明再调工具」（DeepSeek 常见）时：那句话就是全部回复——`read_skill` 实际执行了、结果也进了消息历史，但工具后的第二轮模型请求**永不发起**（日志特征：`role: tool` 有、DeepSeek 请求只有 1 次）。

修复姿势（当前代码已是）：`agent.iter()` + 逐节点流式——`Agent.is_model_request_node` 分支 `node.stream(run.ctx)` 内 `stream_text(delta=True)` 吐增量；`Agent.is_call_tools_node` 分支同样 `node.stream(run.ctx)` 消费事件推进图。**参数是 `run.ctx` 不是 `run`**：传 `run` 报 `'AgentRun' object has no attribute 'state'`。改完必测「阅读当前项目画架构图」（这条话术会诱发先说话再调工具）。

## §2 done 且回答完整，但模型没调 read_skill

「触发」与「跑通」是两回事。实测话术「用技能帮我画一个登录页面的流程图」模型不调 `read_skill` 直接用别的工具干活——SSE 全绿但技能是死的。对策在 prompt.py 清单段落（锚定「技能」术语 + 命中即必须先调 + 禁止只声明意图），当前文案是实测 3/3 触发的版本；**改措辞后必须重跑 3 话术触发可靠性**（testing.md §4）。最终判定永远以服务日志「调用 tools --- read_skill」为准。

## §3 直测把名单写进了真实 dev 库

技能目录与数据库的隔离机制不同：猴子补 `app.db.database.DATA_DIR` 能隔离技能目录（manager 后导入拿到补丁值），但 `app_settings` 走模块级 engine——不隔离就把 `disabled_skills`/`removed_builtins` 写进 dev 库（症状：下轮测试内置技能「拒不复活」、面板启停莫名生效）。完整隔离姿势：`DB_PATH`/`DATABASE_URL`/`db_instance`/`get_unit_work` 四件全重造 + `init_db()` 建表（scripts/skill_direct_test.py 已内置）。污染后清理：`DELETE FROM app_settings WHERE key IN ('disabled_skills','removed_builtins')`。

## §4 技能目录里冒出 __pycache__/文件数变多

跑技能脚本（run_skill_script 用 `python 脚本.py` 直接跑不生成 .pyc；脚本若 import 同目录模块就会）和 compileall 都会在 scripts/ 里留 `__pycache__`。已有双保险：落地 `shutil.ignore_patterns("__pycache__", "*.pyc")`；`load_skill` 统计文件清单时过滤——面板文件数/体量与「该技能带的文件」提示都看不到它（历史教训：6 文件变 8）。`.gitignore` 有全局 `__pycache__/`，不会进 git。

## §5 工具层护栏（面板数字对不上时先想这些）

- 清单最多 64 个技能（字母序截断，超出忽略并 warning）；
- description 存储截 1024、清单展示截 200；`read_skill` 正文截 16000、`read_file` 截 30000、`write_skill_file` 单次写入截 20 万字符；`run_skill_script` 超时默认 60s 最长 120s、stdout/stderr 各截 8000 字符；
- `read_skill_file` 只读文本后缀白名单（.md/.txt/.json/.py/.sh 等），路径 resolve 后必须留在技能目录内——穿越/绝对路径返回文案不抛异常；
- `write_skill_file` 不能写 SKILL.md 与 references/、scripts/、assets/（技能自身文件对模型只读）；`run_skill_script` 只跑 .py；
- run_skill_script 用 `asyncio.to_thread` 包 subprocess——事件循环里同步等子进程会把整个服务卡死，改这段代码千万别改回同步 subprocess.run；子进程环境注入 `PYTHONUTF8=1`（Windows 子进程默认 GBK，中文输出会解码乱码）。

## §6 行尾与编辑工具（改 app/ 老文件时）

- 本机 Git Bash 的 `grep -q $'\r'` 对 CRLF 检测**完全不可靠**（全部误报 LF）——行尾判定用 python 字节统计（`data.count(b'\r\n')`）或信 Edit 工具报错。
- Edit 工具对 CRLF 文件可能报 `workspace_edit_match_not_found` 但 new 内容**实际已落盘一半**（出现过：报失败的替换其实写入了，同文件另一处却没改）——`app/` CRLF 文件一律 python 字节级替换，改完立即 `compileall` + 全链 import 验证。
- `app/` 主体 CRLF；`app/mcp/`、`app/skills/`、`web/`、`docs/` 是 LF。

## §7 冒烟脚本 shell 坑

- curl JSON body 在脚本单引号里**不要再转义引号**：`-d '{"enabled": false}'`；写成 `-d '{\"enabled\": false}'` 会把反斜杠原样发出 → 422。
- curl URL 路径段用 ASCII（中文路径不编码会 422），断言文案里再用中文。
- 后台 Bash 任务里起服务用 `run_in_background` 的正式任务，前台 `nohup &` 会随命令超时被杀（丢过第一个服务）。
