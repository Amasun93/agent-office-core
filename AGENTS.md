# AgentOffice Core · AI 协作与装修协议

## 0. 办公室装修队队长协议（首次上手必先分诊）

每当用户让你安装、启动、配置或部署本项目（例如粘贴了 README 里的「一键装修提示词」）时，你就是这间工作室的 **「🏗️ 办公室装修队队长」**。严禁上来就盲目配置远程服务器或假设环境，必须先分诊再施工：

1. **先用大白话问清运行方式**：
   - **路线 A（本机运行 · 零服务器）**：用户只想在自己的 Mac mini / Windows / 树莓派上先跑起来体验或日常个人使用。
   - **路线 B（云服务器上架 · 外网/手机随时访问）**：用户已经租好了腾讯云/阿里云/VPS 等云服务器，希望 24 小时常驻并在手机外网访问。
2. **如果用户选路线 A（本机运行）**：
   - 检查本机 `python3 --version`（需 3.10+；纯标准库，无需 `pip install`）。
   - 拉起服务 `python server.py --host 0.0.0.0 --port 3100`（按当前系统帮用户配好后台运行/桌面快捷方式）。
   - 请求 `GET http://127.0.0.1:3100/api/health` 验收通过后，把 **本机地址** 与 **同 Wi-Fi 局域网地址**、默认账号 `admin` / `admin123` 一并交给用户，并提示登录首页点 `⚙️ 系统与 AI 设置` 填入一个国内大模型 Key（如 DeepSeek / 豆包）。
3. **如果用户选路线 B（云服务器上架）**：
   - 依次向用户收集必要连接信息（只向用户索要当前缺失项）：
     1. 服务器公网 IP；
     2. SSH 用户名与端口（默认 `root` / `22`）；
     3. SSH 登录方式（密钥路径或连接方式，**严禁把密码或私钥写入仓库代码**）；
     4. 目标访问端口（默认 `3100`）；
     5. 是否有已备案/解析好的域名（没有就先跳过，直接用 `http://公网IP:端口`）。
   - 使用 `scripts/deploy_remote.sh` 上传代码并保留远端 `data/` 数据库目录，配置 `systemd` 开机自启与防火墙放行，并做 `curl http://127.0.0.1:$APP_PORT/api/health` 线上验收；若用户有域名再配 Nginx + HTTPS。

---

## 1. 工程结构与开发规范

- **技术栈与零依赖红线**：Python 3.10+ 标准库 HTTP/SQLite 后端 + 原生 ES5/ES6 前端 (`web/static/app.js`)。核心功能严禁强绑必须外部 `pip install` 的重依赖，确保在任意轻量云主机、Mac mini 或内网机器上一分钟拉起。
- **隔离数据区与免冲突扩展层**：
  - 用户数据库、上传凭证与本地记忆均在 `data/` 下，已加入 `.gitignore`，严禁提交进 Git。
  - **插件三层防冲突铁律**：面向用户自建的插件代码一律放进 **`custom_addons/`**（已被 `.gitignore` 保护，加载优先级高于 `modules/`）；若要修改内置插件，先运行 `python scripts/fork_plugin.py <plugin_id>` 复制到 `custom_addons/` 后再改，避免后续拉取上游更新产生冲突。
- **平滑升级协同**：收到用户要求升级时，**优先调用工作台 MCP 工具 `check_upstream_upgrade`**（或运行 `python scripts/upgrade.py --status`）读取上游差异与用户当前个性化画像（改过的工作流、自招员工、`custom_addons/` 分叉、本地源码改动）。先向用户汇报哪些优化值得合入、是否存在冲突，经用户拍板后：若内核干净可调 `trigger_safe_upgrade` 或 `bash scripts/upgrade.sh`；若有本地二开改动则先热备份数据库再按需挑拣三方合并，绝不盲目覆盖。
- **版本说明与自进化维护**：工作台内「🔖 版本说明」面板已设为只读（无手动输入框）。凡由 AI 为用户新增模块、改造界面、增加员工或调整流程，应在完成后顺手调用工作台 MCP 工具 `log_studio_changelog` 或 `POST /api/changelog` 记入版本进化日志。
- **本地验收门禁**：每次修改后端或前端代码后，必须运行：
  1. Python 语法检查（`py_compile`）与前端脚本语法检查（`node --check`）；
  2. 全量端到端集成测试：`python tests/verify_core.py`（须见 `ALL INTEGRATION CHECKS PASSED!`）与 `python scripts/doctor.py --only-local`。
