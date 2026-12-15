# 自定义插件扩展与免冲突覆盖目录 (`custom_addons/`)

这个目录受 `.gitignore` 保护，专门用来存放**你自己写的新模块**或**基于官方模块二开的版本**。以后仓库发布新版本时执行一键升级，**不会覆盖你放在这里面的任何代码**。

---

## 两条黄金法则

1. **官方更新通道 (`modules/`)**：跟随 GitHub 主仓库演进，请勿直接修改其中的官方内置模块源码。
2. **个人扩展通道 (`custom_addons/`)**：加载优先级高于官方 `modules/`：
   - **想加全新插件**：直接在 `custom_addons/<你的模块id>/` 下放入 `manifest.json`、`backend.py`、`panel.js` 即可（写法见根目录 `PLUGIN_DEV_GUIDE.md`），重启工作台自动出现在「部门市场 → 办公室配置」。
   - **想二开/魔改官方模块（如日程、记账、看板）**：不要直接改 `modules/xxx`，运行一次：
     ```bash
     python scripts/fork_plugin.py schedule_todos
     ```
     或在工作台「⚙️ 系统与 AI 设置 → 🔄 升级与插件防冲突中心」点一键分叉。系统会自动把 `modules/schedule_todos` 完整复制到 `custom_addons/schedule_todos`，此后优先加载你的定制版；未来官方 `modules/schedule_todos` 照常接收更新，互不打架。

> **免代码定制**：如果只是新增简单的清单台账、三列看板或外嵌网页工具，直接在工作台「🏬 部门市场 → + 新建办公模块」生成即可，它们保存在 `data/` 数据库中，同样零冲突升级。
