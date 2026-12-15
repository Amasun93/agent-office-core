# 5 分钟开发业务扩展模块指南 (`PLUGIN_DEV_GUIDE.md`)

AgentOffice Core 采用 **「微内核 (`core/`) + 零侵入插件 (`modules/`)」** 架构。你可以复制内置示例 `modules/quick_notes/` 快速开发自己的垂直业务模块（例如：车改配件 SKU 库、闲鱼订单台账、学员档案等）。

## 1. 插件目录规范

```text
modules/
└── my_module/
    ├── manifest.json   # 插件元信息（必填）
    ├── backend.py      # SQLite 建表、REST 接口与 MCP/AI 工具（可选）
    └── panel.js        # 前端渲染挂载脚本（可选）
```

## 2. `manifest.json` 示例

```json
{
  "id": "my_module",
  "name": "我的业务看板",
  "icon": "📦",
  "version": "1.0.0",
  "description": "一句话说明这个模块解决什么业务问题",
  "enabled": true
}
```

## 3. `backend.py` 标准接口

系统启动时会自动调用 `register(ctx)`：
- `ctx.get_db()` / `ctx.db_lock`：安全读写共享 SQLite 主库（**严禁在 `with ctx.db_lock:` 内执行外部网络请求**）。
- `ctx.route("GET", "/items", handler)`：自动挂载为 `/api/ext/my_module/items`。
- `ctx.register_tool(name=..., description=..., input_schema=..., handler=...)`：自动暴露给 `/mcp` 工具总线。
- `ctx.set_summary_provider(fn)`：返回一段简短文本，供阿秘等数字员工回答问题时自动感知该模块当前实时状态。

## 4. `panel.js` 前端挂载约定

```javascript
(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.my_module = {
    async mount(container, ctx) {
      // ctx.api(url, opts), ctx.esc(str), ctx.toast(msg)
      container.innerHTML = `<div class="bento-card">Hello Plugin!</div>`;
    }
  };
})();
```
