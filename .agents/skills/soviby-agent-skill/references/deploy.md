# 技能相关部署

「什么时候看」：改了技能系统代码（app/skills/、tools/skills.py、prompt.py 的清单段落），要把新版部署到 NAS 时。示例技能放 `data/skills/` 是运行时数据，不需要部署。

镜像构建与容器重建的完整命令（钉 PyPI、后台 build、build.log 轮询）见 soviby-agent-deploy 技能 deploy.md——本文只讲技能相关差异与部署后验证。

## 构建上下文必须含 app/skills/

`app/skills/` 是技能系统的**代码包**（manager.py 等），上下文缺了它服务直接 import 失败起不来；`builtin/` 当前为空（无内置示例，技能一律放 `data/skills/`）。曾踩过：一次部署的构建上下文缺 `app/skills/`，容器起来后 `data/skills/` 为空、面板无技能可看。

推送上下文（tar 管道，排除项照旧）：

```bash
cd 仓库根
tar -czf - --exclude='data' --exclude='.git' --exclude='.venv' --exclude='__pycache__' \
  --exclude='.agents' --exclude='.zwork' --exclude='.env' --exclude='docs/local-endpoints.md' \
  app web docs AGENTS.md README.md pyproject.toml uv.lock Dockerfile requirements-docker.txt \
  | ssh <NAS内网IP> "tar -xz -C /volume1/docker/soviby-agent-py/build/"
```

推完在 NAS 侧核验再开构建：

```bash
ls /volume1/docker/soviby-agent-py/build/app/skills/manager.py
grep -c 'agent.iter' /volume1/docker/soviby-agent-py/build/app/agent_loop/agent.py
```

## 挂载与参数（与常规部署一致）

- `data:/app/data:rw` 一个挂载覆盖数据库与 `data/skills/`——**技能不需要新增挂载**；
- `.env:ro`、`ADMIN_EMAILS`、`--network soviby-mcp`、`--dns`×2、`unless-stopped` 照 soviby-agent-deploy。

## 部署后技能验证清单

1. **扫描日志**：`docker logs soviby-agent-py 2>&1 | grep '技能扫描完成'`——数量、停用数、异常数对得上（builtin 为空，不会再有「内置技能已落地」日志）。
2. **接口**：管理员 `GET /admin/skills` 列表含 `data/skills/` 里的技能、`fileCount` 正确、无 error。
3. **触发**：`skill_smoke.py --base http://<NAS内网IP>:3110 ...`（含 SSE，真实地址见仓库 `docs/local-endpoints.md`，不入库）+ 日志 grep read_skill（testing.md §3）；画图话术再断言 write_skill_file/run_skill_script 出现、产物落盘。
4. **持久化**：老账号/老聊天照 soviby-agent-deploy 的持久化三查。

## 技能目录的运行时事实

- `data/skills/` 是挂载卷里的运行时数据：管理员在面板删除技能、改启停都持久在这里，**重建容器不丢**；
- 内置机制（首启落地 + 删除记墓碑 `removed_builtins`）保留，当前 builtin 为空所以不会自动落地任何技能；
- 给 NAS 手动加技能：把技能目录放进 NAS 的 `/volume1/docker/soviby-agent-py/data/skills/`，面板点「重新加载」即可，无需重建容器。
