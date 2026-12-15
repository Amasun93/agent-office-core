# AgentOffice Core Architecture

> **Core Philosophy: One Clean Kernel, Extensible Domain Packs**
>
> AgentOffice Core separates the generic agent-collaboration kernel (IM, unified work tracking, role-decoupled workforce, office visualizer, BYOA & MCP connectivity) from industry-specific employee templates, workflows, and workspace modules.

---

## 1. Layered Design (5 Core Layers)

| Layer | Responsibility | Implementation Status |
| :--- | :--- | :--- |
| **1. Gateway & Client** | Web workspace (`/`), focused mobile/team IM (`/im`), pixel office (`/office`), big-screen cockpit (`/tv`), authentication, token-free zero-dep HTTP server | ✅ v3.0.0 已实现 |
| **2. Conversation & IM Hub** | Multi-room team/DM chat, `@mention` routing, smart fallback routing by capability keywords, handoff tickets, voice-ready desktop/mobile composer | ✅ v3.0.0 已实现 |
| **3. Unified Work Execution Engine (`work_items`)** | Single source of truth aggregating active tasks across chat follow-ups, workflow runs (`org_workflow_runs`), approval tickets (`handoff_tickets`), and BYOA dispatches with atomic status transitions & audit timeline | ✅ v3.0.0 已实现 |
| **4. Role-Decoupled Workforce & Knowledge** | Role-based core primitives (`role_key`: `secretary`, `hr`, `architect`, `designer`), editable employee aliases, structured working-memory retrieval, skill cards, optional department packs, and pluggable knowledge taxonomy | ✅ v3.0.0 角色解耦已实现；🧭 知识库三维联邦接入规划中 |
| **5. Model, Local Compute (BYOA) & MCP Hub** | Multi-provider domestic/cloud LLM gateway, local agent dispatch bridge (BYOA) with dual-key auth, read/write MCP protocol endpoint, and non-destructive upgrade guard | ✅ v3.0.0 已实现 |

---

## 2. Core Design Principles

1. **5-Entry Navigation Mental Model**
   - Top-level workspace navigation stays strictly focused on **首页 (Home) / 消息 (Messages) / 工作 (Work) / 团队 (Team & Market) / 办公室 (Office)**, plus an on-demand **办公室配置 (Workspace Modules)** section and **⚙️ 设置 (System, Models & BYOA/MCP)** at the bottom.
2. **Role Keys Over Hardcoded Names (`role_key`)**
   - Internal routing, archival guards, workflow fallbacks, and BYOA fallback targets resolve via semantic `role_key` (`secretary`, `hr`, `architect`, `designer`) instead of fixed display nicknames. Teams can rename core specialists freely without breaking orchestration.
3. **Minimal Fresh Defaults, On-Demand Packs**
   - A fresh installation ships cleanly with core roles and the universal meeting closed-loop workflow (`wf_meeting_closed_loop`). Domain suites, specialized roles, and workflows start as optional catalog templates and activate only when chosen.
4. **Unified Work Lifecycle (`work_items`)**
   - Chat replies, team workflow dispatches, human approval tickets, and local BYOA executions converge into one unified **Work Center (`工作`)** with status filters (`waiting_you`, `running`, `done`, `archived`) and one-click actions (`approve`, `reject`, `advance`, `complete`, `archive`).
5. **Non-Destructive Customizability & Upgrades**
   - Custom modules live cleanly under `modules/` via JSON manifests without modifying core tables; upgrades preserve custom modules, employee memories, and existing database configurations.

---

## 3. Roadmap: Team Charter & Three-Layer Knowledge Architecture (`🧭 规划中`)

To keep AgentOffice Core clean while supporting complex real-world organizations:

- **Decoupled Team Charter & Portable Employee Packs** (`🧭 规划中`):
  - Separate organization-wide charter/redlines from model prompts and exportable role packages (JD + initial memory + skill cards + linked workflow).
- **Three-Layer Pluggable Knowledge Taxonomy** (`🧭 规划中`):
  1. **多媒体知识库 (Media Knowledge Base)**: Indexed audio/video assets, transcripts, visual references, and finished media deliverables.
  2. **公司知识库 · 含产品知识库 (Company & Product Knowledge Base)**: Authoritative team SOPs, product specs, pricing boundaries, project records, and sanitized case studies.
  3. **个人知识库 (Personal Knowledge Base)**: Strictly scope-isolated founder notes, inspiration cards, personal reflections, and private context with opt-in read gates.
