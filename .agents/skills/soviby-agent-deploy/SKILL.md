---
name: soviby-agent-deploy
description: soviby-agent-py 的 NAS 容器部署、更新与冒烟发布工作流。服务端修改后重建镜像、重建容器（.env 只读挂载 + data/ 数据目录挂载）、跑 29 项冒烟与持久化验证、按 AGENTS.md 纪律提交（push 必须等用户明确说「同步」）。用户要求「部署 / 更新容器 / 重新部署 / 上线 / 发布到 NAS / 冒烟测试 / 同步推送」时使用。
---

# soviby-agent-py NAS 部署与发布

服务 = FastAPI（`app/`）+ 原生静态前端（`web/`，无构建）+ SQLite，容器同时托管静态页。
NAS = <NAS内网IP>（真实地址见仓库 `docs/local-endpoints.md`，不入库；aarch64，ssh 免密用户 `Soviby`，docker 免 sudo），服务端口 **3110 → 容器 3000**。
`Dockerfile` / `.dockerignore` 在仓库根；容器名固定 `soviby-agent-py`。

## 铁律（每次必读）

1. **脱敏红线**：`DEEPSEEK_API_KEY` / `AUTH_SECRET` / 用户真实邮箱不进镜像、不进构建上下文、不进技能与文档；`.env` 只走 NAS 文件挂载（细则见 env-facts.md）。
2. **SQLite 持久化**：主库 + `-wal` + `-shm` 必须同在 `data/`（运行时数据目录，含 `mcp/`），重建容器挂整个 data 目录——应用无关闭时 checkpoint，只挂主库删容器 = 数据全丢。
3. **构建只走本技能的离线路径**：NAS dockerd DNS 已失效（`docker pull` 必败），且 docker MCP 的 `build_image` 对该 daemon 报无详情错误，勿用。
4. **长命令 NAS 侧 `nohup` 落盘日志轮询**：AutoClaw 后台 Bash 跑 ssh 会假绿（输出全空且 exit 0）。
5. **push 必须等用户明确说「同步 / 推送」**；改动自测通过即 commit（AGENTS.md 纪律，只 add 本次相关文件）。

## 流程总览

1. **服务端修改自测与提交** → [references/release.md](references/release.md) §1
2. **构建镜像**（uv export → tar 推上下文 → NAS nohup docker build 钉 PyPI IP → 轮询）→ [references/deploy.md](references/deploy.md) §1
3. **重建容器**（data/ 数据目录挂载 + `.env` 只读挂载 + `ADMIN_EMAILS` 环境变量必带）→ [references/deploy.md](references/deploy.md) §2
4. **冒烟 + 持久化验证**（`scripts/smoke.sh` 29 项；重建后三查）→ [references/smoke.md](references/smoke.md)
5. **收尾汇报**（结果 + 未推送数）→ [references/release.md](references/release.md) §2

## 参考索引

| 文件 | 什么时候看 |
|---|---|
| [references/env-facts.md](references/env-facts.md) | **首次部署、换机器、或任何步骤报错时先读**——环境事实与踩坑清单 |
| [references/deploy.md](references/deploy.md) | 构建镜像、重建容器时——完整命令与参数形状 |
| [references/smoke.md](references/smoke.md) | 冒烟 / 持久化验证，或失败排障时 |
| [references/release.md](references/release.md) | 服务端改动前后（自测/提交纪律）、部署完成汇报时 |
| [scripts/smoke.sh](scripts/smoke.sh) | 冒烟执行本体（幂等，可反复跑） |
