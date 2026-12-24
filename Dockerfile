# soviby-agent-py 服务镜像（NAS 离线构建版）
#
# 背景：NAS 的 dockerd DNS 失效，拉取不了任何基础镜像（ghcr.io / Docker Hub 均不可达）。
# 因此基础层改用 NAS 上已有的 rockchin/langbot（其内含官方 python:3.12 运行时与 pip），
# PyPI 域名由构建命令 --add-host 钉到可信 IP（Fastly）。
# 依赖清单由 uv 从 uv.lock 导出（提交时 gitignore，不跟随仓库）：
#   uv export --no-dev --no-emit-project --no-hashes -o requirements-docker.txt
# 密钥不进镜像：.env 被 .dockerignore 排除，运行时以只读方式挂载。
FROM rockchin/langbot:latest

WORKDIR /app

# 依赖装进独立 venv，不污染基础镜像自带的包
COPY requirements-docker.txt ./
RUN python3 -m venv /app/.venv \
 && /app/.venv/bin/pip install --no-cache-dir -r requirements-docker.txt

# 应用代码与前端静态文件（web/ 是原生 ES modules，无构建步骤）
COPY app ./app
COPY web ./web

# 容器内监听 0.0.0.0，端口由 docker -p 映射；HOST/PORT 可被运行时环境变量覆盖
ENV HOST=0.0.0.0 \
    PORT=3000
EXPOSE 3000

# 运行时数据目录：SQLite（data/agent.sqlite）与 MCP 配置（data/mcp/）都在 data/ 下，
# 宿主机以整目录 bind mount 覆盖它即可持久化
RUN mkdir -p /app/data

# 项目本体不经过 pip 安装（uv export 已排除），直接从 /app 导入
CMD ["/app/.venv/bin/python3", "-c", "from app.main import main; main()"]
