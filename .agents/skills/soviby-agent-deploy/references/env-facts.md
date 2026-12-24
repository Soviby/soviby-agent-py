# 环境事实与踩坑清单

**什么时候看**：首次部署、换机器重建、或流程中任何一步报错时——先把这份清单过一遍，绝大多数故障在这里有现成解释。

## NAS 与网络

- NAS = <NAS内网IP>（真实地址见仓库 `docs/local-endpoints.md`，不入库），**aarch64/arm64**；ssh 免密用户 `Soviby`；docker 免 sudo；数据与构建上下文约定在 `/volume1/docker/soviby-agent-py/`。
- **NAS dockerd 的 DNS 已失效**（UGOS 自动生成的 resolv.conf 无 nameserver，`::1:53` 拒连；修复需 root，sudo 要密码）→ `docker pull` 任何镜像必失败；ghcr.io 也不可达。
- **自定义网络容器必须显式 `--dns`（2026-12-22）**：宿主机 resolv.conf 一个 nameserver 都没有，用户自定义网络的容器走 docker 内嵌 DNS（127.0.0.11）且无外部转发器 → 容器内**一切外部域名解析失败**（api.deepseek.com 等），症状是模型 API 报「Connection error.」重试两次后整轮失败；默认 bridge 能通纯属 docker 对 localhost DNS 的 8.8.8.8 兜底替换，不代表 DNS 环境是好的。修复=run 时加 `--dns 223.5.5.5 --dns 8.8.8.8`（实测可解析）。容器内域名解析失败时先 `docker exec <容器> cat /etc/resolv.conf` 看有没有 `# NO EXTERNAL NAMESERVERS DEFINED`。
- NAS 出站网络正常（TCP/UDP 通），只是域名解析坏 → 装 PyPI 依赖用 `--add-host` 钉 Fastly IP：`pypi.org=151.101.192.223`、`files.pythonhosted.org=151.101.64.223`。IP 若失效，在本机用 `powershell Resolve-DnsName -Server 223.5.5.5 <域名>` 重查。
- 本机局域网网关（真实地址见 `docs/local-endpoints.md`）的 DNS 有污染（docker.io 曾解析到无关 IP），不要信它；可信解析走 223.5.5.5。
- git 远端：`origin` = Gitea（内网地址优先，外网地址备用；真实地址见 `docs/local-endpoints.md`，不入库）；`upstream` 只读勿推。

## 工具坑

- **docker MCP 的 build_image 对这台远程 daemon 报无详情错误**，勿用；构建走 deploy.md 的 ssh 离线路径。
- **AutoClaw 后台 Bash 任务跑 ssh：输出会全空且 exit 0（假绿）** → 长命令一律 NAS 侧 `nohup` 落盘日志 + ssh 轮询日志与产物，绝不只信退出码。
- **scp 不可用**（NAS sftp 拒绝路径）→ 传文件一律 `cat 本地文件 | ssh Soviby@<NAS内网IP> "cat > 远端路径"`。
- docker MCP `run_container` 的参数形状：`ports` = `{"3000/tcp": ["0.0.0.0", 3110]}`（**单绑定数组**，不是绑定数组的数组）；`volumes` = `["源:目标:模式", ...]`。
- 基础镜像 `rockchin/langbot`（NAS 已有，内含官方 Python 3.12.16 + pip）在 `/app` 自带旧 venv：`python3 -m venv` 会复用目录并「卸旧装新」，同名包被我们的钉版全部覆盖；其残留自有包不被本项目引用，属预期、不影响运行。

## 脱敏红线（细则）

- `DEEPSEEK_API_KEY` / `AUTH_SECRET` / 用户真实邮箱：不进镜像、不进构建上下文（`.dockerignore` 已排 `.env`）、不进技能与文档（真实管理员邮箱一律写「见 NAS `.env` 的 `ADMIN_EMAILS`」）、不回显到对话与日志。
- `.env` 权威副本在 NAS `/volume1/docker/soviby-agent-py/.env`（权限 600）；本地 `.env` 只管本地开发。改配置 = 改 NAS 文件后重启容器。
- 冒烟只用一次性测试账号（`docker-smoke@gmail.com` / `smoke-admin@gmail.com`，密码见 smoke.sh），它们留在库里无碍。
- 内外网地址同此红线（2026-12-24 定案）：NAS IP、Gitea 内外网 URL、局域网网关不进 git、不进构建上下文——仓库内一律写占位符（`<NAS内网IP>` 等）并指向 `docs/local-endpoints.md`，两张部署 tar 的 `--exclude` 已排除该文件。
