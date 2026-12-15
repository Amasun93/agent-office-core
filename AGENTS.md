# AI Coding Guide (`AGENTS.md`)

如果你正在用 AI 编程助手基于 **AgentOffice Core** 扩展业务功能，请遵守以下架构与体验约定：

1. **核心与业务严格分离**：
   - `core/`（数据库认证、国内模型网关、内置记忆引擎、人事与 5 大区人才市场、对话动作分发 `chat_actions.py`、IM 协同、赛博办公室）保持行业中立，**不要把垂直业务表直接硬编码进 `core/` 或 `server.py`**。
   - 所有新业务请放在 `modules/<plugin_id>/` 下，参照 `modules/schedule_todos/` 与 `PLUGIN_DEV_GUIDE.md` 实现插件市场可插拔挂载。
2. **体验铁律（阿设视觉与交互规范）**：
   - **小白化**：不要在网页前端文案、按钮或弹窗里暴露 `Gherkin`、`Encounter`、`FTS5`、`蒸馏`、`网关` 等工程师术语，底层经验引擎自动运作，对外统一呈现「工作经验本」。
   - **Chat is all you need**：新功能优先提供一个输入框，让用户用一句话（打字或系统语音转文字）交代任务或查询状态，少做复杂多字段填表弹窗。
3. **并发与隐私铁律**：
   - SQLite 操作必须使用 `with ctx.db_lock:` 且在毫秒级内结束；外部 HTTP / LLM / IMAP / MQTT 请求严禁包在写锁内。
   - 前端静态资源必须自包含、不依赖海外 CDN，以保证无域名/纯 IP 环境秒开。
4. **验证要求**：
   - 任何修改后请运行 `python tests/verify_core.py` 确认全套测试通过。
