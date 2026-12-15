# 5 分钟开发业务扩展模块指南 (`PLUGIN_DEV_GUIDE.md`)

AgentOffice Core 采用 **「微内核 (`core/`) + 零侵入插件 (`modules/`)」** 架构。你可以复制内置插件 `modules/schedule_todos/` 快速开发自己的垂直业务模块（例如：车改配件 SKU 库、生产排单台账、课程学生管理等）。

> **交互风格铁律（阿设把关）**：所有给普通人用的业务插件，**顶部优先放一个单行对话框**（用一句话就能录入或查询），不要一上来堆砌 6~8 个必填输入框；卡片保持足够留白和大白话提示。

## 1. 插件目录规范

```text
modules/
└── my_module/
    ├── manifest.json   # 插件元信息（必填）
    ├── backend.py      # SQLite 建表、REST 接口与一句话 /quick 解析（可选）
    └── panel.js        # 前端渲染挂载脚本（可选）
```

## 2. `manifest.json` 示例

```json
{
  "id": "my_module",
  "name": "我的业务看板",
  "icon": "📦",
  "category": "经营与业务",
  "sort_order": 90,
  "version": "1.0.0",
  "default_enabled": false,
  "paired_agents": ["阿秘"],
  "quick_example": "在首页对阿秘说一句触发这个插件的话",
  "description": "用通俗大白话说明这个插件解决什么问题"
}
```

## 3. `backend.py` 标准接口

系统启动时会自动调用 `register(ctx)`：
- `ctx.get_db()` / `ctx.db_lock`：安全读写共享 SQLite 主库（**严禁在 `with ctx.db_lock:` 内执行外部网络/大模型请求**）。
- `ctx.route("GET", "/items", handler)`：自动挂载为 `/api/ext/my_module/items`。
- 建议实现 `POST /quick` 路由接收 `{ "text": "..." }`，方便你的顶部单行对话框和首页 `core/chat_actions.py` 复用同一套口语解析逻辑。
- `ctx.register_tool(...)`：自动暴露给 `/mcp` 工具总线。
- `ctx.set_summary_provider(fn)`：返回一段简短中文摘要，供数字员工对话时自动感知该模块最新状态。

## 4. `panel.js` 前端挂载约定

```javascript
(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.my_module = {
    async mount(container, ctx) {
      // ctx 提供: api(url, opts), esc(str), toast(msg), switchTab(tab, pid), askAgent(alias, prompt)
      container.innerHTML = `<div class="bento-card">Hello Plugin!</div>`;
    }
  };
})();
```
