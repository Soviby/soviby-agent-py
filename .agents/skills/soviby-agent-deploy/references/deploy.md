# 构建镜像与重建容器

**什么时候看**：需要构建新镜像或重建容器时。环境前提（DNS 废、假绿后台任务、scp 不可用）见 [env-facts.md](env-facts.md)，下面命令已按坑规避写法给出。

## 1. 构建镜像（NAS 离线构建，四步）

### 1.1 导出依赖清单（本机执行；requirements-docker.txt 已 gitignore）

```bash
C:/Users/Soviby/.local/bin/uv.exe export --no-dev --no-emit-project --no-hashes -o /tmp/requirements-docker.txt
```

### 1.2 打包干净上下文并推送

```bash
tar --exclude=.git --exclude=.venv --exclude=.zwork --exclude='.env' --exclude='.env.*' \
    --exclude='data' --exclude='__pycache__' --exclude='backups' --exclude='docs/local-endpoints.md' \
    -czf /tmp/soviby-build.tgz -C <仓库根> .
ssh Soviby@<NAS内网IP> "mkdir -p /volume1/docker/soviby-agent-py/build"
cat /tmp/soviby-build.tgz | ssh Soviby@<NAS内网IP> "tar -xzf - -C /volume1/docker/soviby-agent-py/build"
cat /tmp/requirements-docker.txt | ssh Soviby@<NAS内网IP> "cat > /volume1/docker/soviby-agent-py/build/requirements-docker.txt"
cat <仓库根>/Dockerfile | ssh Soviby@<NAS内网IP> "cat > /volume1/docker/soviby-agent-py/build/Dockerfile"
```

### 1.3 NAS 侧构建（nohup 落盘日志，钉 PyPI IP）

```bash
ssh Soviby@<NAS内网IP> "cd /volume1/docker/soviby-agent-py/build && rm -f build.log && \
  nohup sh -c 'docker build --add-host pypi.org:151.101.192.223 \
  --add-host files.pythonhosted.org:151.101.64.223 \
  -t soviby-agent-py:latest . 2>&1; echo BUILD_EXIT=\$?' > build.log 2>&1 < /dev/null & echo STARTED"
```

### 1.4 轮询直到出结果（本机有界等待；超时未完再轮一轮）

```bash
ssh Soviby@<NAS内网IP> 'bash -s' <<'REMOTE'
for i in $(seq 1 100); do
  grep -q '^BUILD_EXIT=' /volume1/docker/soviby-agent-py/build/build.log 2>/dev/null && break
  sleep 5
done
grep '^BUILD_EXIT=' /volume1/docker/soviby-agent-py/build/build.log || echo STILL_RUNNING
tail -12 /volume1/docker/soviby-agent-py/build/build.log
REMOTE
```

已知行为：langbot 基础镜像的旧 venv 会被 `python3 -m venv` 复用并逐包覆盖（见 [env-facts.md](env-facts.md)），属预期。

## 2. 重建容器（参数缺一不可）

### 2.1 数据目录 data/（运行时数据统一在这里）

```bash
ssh Soviby@<NAS内网IP> "mkdir -p /volume1/docker/soviby-agent-py/data && \
  chmod 600 /volume1/docker/soviby-agent-py/.env"
```

`data/` 里是 `agent.sqlite` + `-wal` + `-shm`（三者必须同在，应用无关闭时 checkpoint）和 `mcp/`（servers.json + examples 演示脚本）。2026-12-22 起 mcp 目录并入 data（NAS 侧 `mv .../mcp .../data/mcp` 一次性完成），重建容器挂整个 data 目录即可全部持久化。

`.env` 首次部署：`cat <仓库根>/.env | ssh Soviby@<NAS内网IP> "cat > /volume1/docker/soviby-agent-py/.env && chmod 600 /volume1/docker/soviby-agent-py/.env"`。之后 NAS 侧文件即权威副本。

### 2.2 容器参数

流程：stop → remove → create + start（容器名固定 `soviby-agent-py`）。docker MCP `run_container` 参数形状：

- `ports`：`{"3000/tcp": ["0.0.0.0", 3110]}`
- `volumes`（2 个挂载，顺序无关）：
  - `/volume1/docker/soviby-agent-py/.env:/app/.env:ro`
  - `/volume1/docker/soviby-agent-py/data:/app/data:rw` ← **数据目录（2026-12-22 起）**：应用把 SQLite（`data/agent.sqlite` + `-wal` + `-shm`）与 MCP 配置（`data/mcp/`，servers.json + examples）统一放 data/，整目录挂载即全部持久化，不再单挂三文件与 mcp
- `environment`：`ADMIN_EMAILS` = **NAS `.env` 里的管理员邮箱 + `smoke-admin@gmail.com`**（冒烟 admin 路径用；重建容器必须带，否则冒烟账号降级 member）

等价命令（2026-12-22 起，`--network` 与 `--dns` 必带）：`docker run -d --name soviby-agent-py --network soviby-mcp --dns 223.5.5.5 --dns 8.8.8.8 -p 3110:3000 -e ADMIN_EMAILS=... <上述 2 个 -v> soviby-agent-py:latest`。`--network soviby-mcp` 让容器以名字直连 MCP 服务容器 `mini-sql-mcp`（3111→8000，见 soviby-agent-mcp 技能 accept.md）；`--dns` 给内嵌 DNS 补外部转发器，缺了容器内外部域名解析全废（见 [env-facts.md](env-facts.md)），模型 API 直接 Connection error。

依赖容器：`mini-sql-mcp`（`docker network create soviby-mcp` 先建网络；mini-sql 容器不在时 soviby-agent-py 照常启动，仅 mini-sql 服务显示连接失败）。

补自动重启（MCP 设不了，ssh 一次性补）：`ssh Soviby@<NAS内网IP> "docker update --restart unless-stopped soviby-agent-py"`。

等服务就绪：轮询 `GET http://<NAS内网IP>:3110/app/info` 出 200（约 10–30 秒）。`<NAS内网IP>` 的真实值见仓库 `docs/local-endpoints.md`（gitignored，不入库）。
