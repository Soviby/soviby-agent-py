"""MCP（Model Context Protocol）支持：连接外部工具服务，发现并注册它们的工具。

包结构：
- log.py     环形日志 Handler，挂在 "app.mcp" logger 上（管理面板实时日志数据源；stdout 由 app/logger.py 统一输出）
- config.py  data/mcp/servers.json 的解析与校验（Claude Desktop 同款 mcpServers 格式）
- manager.py 服务管理器：连接/重连/增删改查，把已连接工具集交给 Agent
"""
