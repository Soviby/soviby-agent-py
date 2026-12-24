# 冒烟与持久化验证

**什么时候看**：部署后验证、或冒烟 / 持久化验证失败排障时。

## 1. 跑冒烟

```bash
BASE=http://<NAS内网IP>:3110 bash <本技能目录>/scripts/smoke.sh
```

`<NAS内网IP>` 的真实值见仓库 `docs/local-endpoints.md`（gitignored，不入库）。

29 项覆盖：静态 6 文件、`/app/info`、注册/重复注册/短密码/错密码、`/me/info` 双角色、`/admin/config` 无token/member/admin 三级、真实 DeepSeek SSE 两轮（首事件 chat、token 事件流、done）、历史 5 条（含新会话欢迎语 intro）、跨用户 403 / 不存在 404、未知页 404。脚本**幂等**（重复注册按「已存在」通过），可反复跑。真实 SSE 两轮需要 NAS `.env` 里 `DEEPSEEK_API_KEY` 有效，单轮最长等 180 秒。

## 2. 持久化验证（每次重建容器后必做）

删容器 → 同参数重建（见 [deploy.md](deploy.md) §2）→ 三查：

1. 冒烟期注册的旧账号能登录（拿得到 token）；
2. 冒烟期聊天的历史条数不变（欢迎语功能上线前的老会话为 4 条且首条 user；其后的新会话首条是欢迎语，条数=轮数×2+1）；
3. admin 角色仍生效（`/me/info` 返回 `"role":"admin"`）。

三项全过才算部署完成。

## 3. 失败排障

- 先读完整输出，再读容器日志：`ssh Soviby@<NAS内网IP> "docker logs --tail 50 soviby-agent-py"`；定位根因修完**重跑全量**，不得带失败交付。
- 登录 400 但服务正常：先查容器库 user 表（`docker exec soviby-agent-py python3 -c "import sqlite3;print(sqlite3.connect('/app/data/agent.sqlite').execute('select email from user').fetchall())"`）——多半是账号在另一个库（本地 dev 库 vs NAS 容器库是独立的）。
- 数据「丢了」：回想是否只挂了主库没挂 `-wal`/`-shm`（见 [deploy.md](deploy.md) §2.1）。
- 容器日志出现 `InsecureKeyLengthWarning`：`AUTH_SECRET` 不足 32 字节，提醒用户换长随机串（改 NAS `.env` 后重启容器生效）。
