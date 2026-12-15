# AI Coding Guide (`AGENTS.md`)

如果你正在用 AI 编程助手基于 **AgentOffice Core** 扩展业务功能，请遵守以下架构约定：

1. **核心与业务严格分离**：
   - `core/`（数据库认证、国内模型网关、`CogMem-Gherkin` 记忆引擎、人事与人才市场、IM 协同、赛博办公室）保持行业中立，**不要把垂直业务表或业务路由直接硬编码进 `core/` 或 `server.py`**。
   - 所有新业务请放在 `modules/<plugin_id>/` 下，参照 `modules/quick_notes/` 与 `PLUGIN_DEV_GUIDE.md` 实现自动发现挂载。
2. **并发与隐私铁律**：
   - SQLite 操作必须使用 `with ctx.db_lock:` 且在毫秒级内结束；外部 HTTP / LLM 请求严禁包在写锁内。
   - 前端静态资源必须自包含、不依赖海外 CDN，以保证无域名/内网/纯 IP 环境秒开。
3. **验证要求**：
   - 任何修改后请运行 `python tests/verify_core.py` 确认核心三件套与扩展模块全部通过。
