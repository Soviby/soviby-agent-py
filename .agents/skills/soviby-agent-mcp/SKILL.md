---
name: soviby-agent-mcp
description: soviby-agent-py 的 MCP 接入、冒烟与部署工作流。接入新 MCP 服务（stdio/流式 HTTP）、开发独立 MCP 服务器后接入测试、跑 MCP 接口冒烟与 SSE 端到端、排查 MCP 连不上/工具没注册、NAS 部署带 data 数据目录挂载。用户说「接个 MCP」「接入新 MCP 服务」「接独立 MCP」「MCP 冒烟」「MCP 测试」「MCP 部署」「MCP 连不上」「工具没注册」时使用。写 app/mcp 服务端代码的规范看 soviby-agent-code，镜像构建与容器重建看 soviby-agent-deploy。
---

# MCP 接入与冒烟

## 定位

本项目的 MCP 客户端内置于 `app/mcp/`（pydantic-ai 自带 fastmcp，零新增依赖）：每次重启自动读配置、连接全部服务、发现所有工具注册给模型。本技能管三件事：**把一个 MCP 服务接进来**、**证明它真的能用（四层冒烟）**、**部署到 NAS 时带对挂载**。

## 铁律

1. 配置唯一入口是 `data/mcp/servers.json`（data/ 运行时数据目录下，与 data/agent.sqlite 同级；容器内 /app/data/mcp）。gitignored 可带密钥不入库；手编保存后点面板「重新加载」或 `POST /admin/mcp/reload` 生效。
2. MCP 工具**不走** app/tools 注册表——由 manager 以 toolsets 注入 Agent，工具名自动加「服务名_」前缀；服务名显示层可用中文，但给模型的前缀只保留 `[A-Za-z0-9_-]`。
3. 自写 MCP 服务器：stdout 逐行 JSON-RPC 且**必须 UTF-8 字节输出**（Windows 管道默认 GBK 会炸掉客户端解码）；通知不回包；对未知方法（含客户端先发的 `server/discover`）回 -32601 属正常回退。
4. 接入顺序：协议直测 → servers.json 接入 → 3110 冒烟 → 浏览器面板；只有改了 app/ 服务端代码才需要重建镜像部署。
5. 断言以 `/admin/mcp` 返回与 SSE `done` 事件内容为准；后台任务的 stdout 有缓冲，服务端日志只作旁证。
6. NAS 重建容器必须带数据目录挂载 `/app/data:rw`（SQLite 与 MCP 配置全在里面，缺了配置随容器删除）；stdio 型服务还需容器里有对应运行时（python3 镜像自带，node/npx 类要看基础镜像）。
7. 提交纪律以仓库根 AGENTS.md 为权威；本技能与 references 是文档，不当编码活顺手改。

## 流程总览（接一个新 MCP 服务）

1. **准备服务**：现成 MCP 服务，或按 accept.md 的最小协议自写（`data/mcp/examples/` 有零依赖模板）。
2. **接入**：手编 `data/mcp/servers.json`，或管理员「设置 → MCP」表单添加（字段表见 accept.md）。
3. **直测**：先在应用外证明协议往返通（smoke.md §1），失败不进下一步。
4. **冒烟**：3110 起服务看启动注册日志 → `scripts/mcp_smoke.py` 接口冒烟 → SSE 端到端让模型真调一次（smoke.md §2–§4）。
5. **浏览器**：MCP 分页看状态卡与「查看工具」展开的工具清单（工具名+描述，= 模型实际拿到的清单），实时日志在「日志」分页；两个分页任一打开就开始 1.5 秒轮询，切换不中断。
6. **部署**：改了服务端代码才重建镜像；容器重建必须带 data 数据目录挂载（命令见 soviby-agent-deploy 技能 deploy.md §2.2）。

## 参考

- [references/accept.md](references/accept.md) —— 配置字段表、UI 添加、自写服务器最小协议与模板（接入前看）
- [references/smoke.md](references/smoke.md) —— 直测/接口/SSE/浏览器四层冒烟（测试时看）
- [references/pitfalls.md](references/pitfalls.md) —— 已知坑与排障顺序（连不上/工具不出现/中文炸连接时看）
