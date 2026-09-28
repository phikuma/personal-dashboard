# 架构设计

> 状态：设计定稿，M1 开工前。实现中如有偏离，先改本文档再改代码。

## 1. 定位

一个自用的、部署在 VPS 上的「带事项管理的 Codex」：

- **待办**：嘀嗒清单式的任务管理（清单、看板、子任务、日期、重复、提醒），以及番茄钟。
- **云盘**：个人文件存储，可作为任务附件，agent 可读。
- **Agent**：由 Codex 驱动。派给它的活先由它分析、筛选，确认后可以让它在自己的工作目录里执行。

待办系统是控制面（派活、排期、验收），Codex 是执行面。

### 非目标

- 多用户、权限体系
- 离线使用与多端同步
- 原生 App（手机上用 PWA）
- 双向日历同步（CalDAV）。日历只做单向的 ICS 导出（§8.5）

### 初版原则

先把功能跑起来，不在安全和权限上做过度设计。已知的加固项集中列在 §12，功能稳定后再做。

## 2. 关键决策

| 决策 | 选择 | 理由 |
|---|---|---|
| 用户 | 单人 | 自用 |
| 数据库 | SQLite（WAL） | 单机够用，备份就是一个文件 |
| 鉴权 | Cloudflare Access | 应用不实现登录 |
| 对外暴露 | Cloudflare Tunnel，cloudflared 装在宿主机 | VPS 不开入站端口；一个 tunnel 可同时服务 VPS 上的其他站点 |
| 运行方式 | 不用 Docker，app 和 runner 都是宿主机上的 systemd 服务 | 单机、无其他服务，少一层更好排查；Codex 沙箱在宿主机上能正常工作 |
| 前后端 | 同源，FastAPI 托管前端构建产物 | 没有 CORS，Access 和 cookie 最简单 |
| 推送 | Bark | iOS 推送可靠，接入只是一个 HTTP 请求 |
| 离线 | 不做 | 在线优先 + 乐观更新 |
| Agent | Codex 官方 Python SDK（`openai-codex`）+ ChatGPT 订阅登录 | 官方支持的用法，完整的 agent 能力。不用 sub2api：它面向多人拼车、需要 PostgreSQL + Redis、README 自己声明可能违反服务条款 |
| Agent 隔离 | Codex 沙箱（workspace-write） | 限制 agent 执行的命令只能写它自己的目录；更多权限设计见 §12 |
| 云盘存储 | 本地磁盘，以文件系统为准 | agent 和运维都直接操作真实文件；存储层留抽象，以后可换 R2 |

## 3. 系统总览

```
浏览器 / 手机 PWA
      │ https://<domain>
Cloudflare（Access：邮箱验证码登录）
      │ Tunnel
VPS（全部是 systemd 服务）
├─ cloudflared ──▶ 127.0.0.1:8000
├─ app
│  ├─ FastAPI：/api/*、前端静态文件
│  ├─ /mcp：todo 工具（给 agent 用）
│  ├─ SSE：读取 runs/*.jsonl，推送 agent 运行事件
│  ├─ 调度器：提醒、番茄钟到点、定时 agent 任务
│  └─ Bark 推送
└─ runner
   ├─ 从 SQLite 领任务，回写状态和结果
   ├─ 事件写入 runs/<run-id>.jsonl
   └─ AsyncCodex ─ Codex app-server（ChatGPT 订阅）── MCP ──▶ app /mcp
        └─ agent 执行的每条命令都在 Codex 沙箱里运行

data/（见 §6）
```

### 为什么 app 和 runner 分成两个进程

- agent 一次运行动辄几分钟，app 重启（比如发版）不应该打断正在跑的任务。
- app 只能跑一个 uvicorn worker（调度器在进程内），不适合再承担长时间任务。
- 两者共用 `backend/` 的代码和同一个 SQLite（WAL 模式支持多进程读写），runner 只是另一个入口。

## 4. 仓库结构

```
.
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py               # app 入口；lifespan 里启动调度器
│   │   ├── core/                 # 配置、数据库
│   │   ├── models/               # SQLAlchemy 模型
│   │   ├── schemas/              # Pydantic 入参/出参
│   │   ├── api/                  # 对外路由 /api/v1/*
│   │   ├── mcp/                  # todo MCP server
│   │   ├── services/             # 重复规则、提醒、Bark、云盘、agent 队列
│   │   └── runner/               # runner 入口：python -m app.runner
│   │       ├── main.py           # 领任务、执行、回写
│   │       ├── codex_adapter.py  # Codex 适配层（换 agent 只改这里）
│   │       └── workspace.py      # 工作区、git 快照
│   └── tests/
├── frontend/
│   └── src/
│       ├── components/ui/        # shadcn 组件
│       ├── features/             # tasks / lists / drive / agent / settings
│       ├── lib/api/              # 由 OpenAPI 生成的类型与客户端
│       ├── routes/
│       └── stores/
├── deploy/
│   ├── systemd/                  # pd-app.service、pd-runner.service
│   ├── deploy.sh                 # 拉代码、迁移、构建前端、重启服务
│   ├── app.env.example           # /etc/pd/app.env 模板
│   ├── cloudflared/              # tunnel ingress 示例
│   ├── litestream.example.yml    # SQLite → R2 备份
│   └── agent-home/               # agent 家的初始内容（AGENTS.md、.gitignore）
└── docs/
    ├── ARCHITECTURE.md
    ├── deploy.md                 # 首次上线与日常发布手册
    └── codex-proxy.md
```

根目录下 `uv init` 生成的 `pyproject.toml`、`main.py`、`.python-version` 在 M1 开始时移入 `backend/`。

## 5. 技术栈

### 前端

- Vite + React + TypeScript，包管理用 npm
- Tailwind CSS v4 + shadcn/ui
- React Router（SPA 模式）
- TanStack Query：服务端状态、乐观更新
- Zustand：少量纯 UI 状态
- dnd-kit：拖拽排序、看板跨列拖动（触屏上用长按触发，避免和页面滚动冲突）
- date-fns：日期处理
- openapi-typescript + openapi-fetch：从后端 OpenAPI 生成类型化客户端
- react-markdown：任务正文、agent 输出
- vite-plugin-pwa：可安装到主屏幕（不做离线数据缓存）

### 后端（app + runner）

- Python 3.12，uv
- FastAPI，**单个 uvicorn worker**（调度器在进程内，多 worker 会重复调度）
- SQLAlchemy 2.0（同步）+ Alembic；Pydantic v2 + pydantic-settings
- APScheduler：提醒扫描、定时 agent 任务
- python-dateutil：RRULE 计算
- httpx：调用 Bark
- MCP 官方 Python SDK：todo MCP server，挂在 FastAPI 上
- `openai-codex`（`AsyncCodex`）：runner 驱动 Codex
- pytest，ruff

### 服务器上需要安装

- uv、node + npm（构建前端）
- bubblewrap（Codex 沙箱；Codex 本身随 Python SDK 安装）
- git、ripgrep、pandoc（给 agent 用）

## 6. 部署

### 服务

| 服务 | 说明 |
|---|---|
| cloudflared | ingress 指向 `http://localhost:8000` |
| pd-app | uvicorn（`backend/.venv`），只监听 `127.0.0.1:8000`，单 worker |
| pd-runner | `python -m app.runner` |

初版 app 和 runner 用同一个系统用户运行。

### 数据目录

```
data/
├── app.db         SQLite
├── drive/         云盘根目录（真实文件树）
├── trash/         云盘回收站
├── uploads/       分片上传临时目录
├── agent/         agent 的家（git 仓库，见 §9.4）
├── agent-env/     agent 自装的工具与缓存（uv、npm 等的缓存目录指向这里）
├── runs/          agent 运行事件日志 <run-id>.jsonl
└── codex/         CODEX_HOME：Codex 登录凭据与会话
```

### Cloudflare 相关

- Tunnel + Access 保护整个域名。Access 会话时长设长一些（如 1 个月），减少 PWA 里 fetch 被登录重定向打断；前端遇到这类失败时提示刷新页面。
- 免费计划单个请求体上限 100MB，因此云盘上传必须分片（§8.4）。
- 源站约 100 秒没有数据会被断开（524），因此 SSE 每 15 秒发一次心跳注释。
- `/ics/*`（日历订阅，§8.5）必须配置 Access Bypass 策略：日历应用无法完成 Access 登录，Google 日历还是从它自己的服务器拉取。如果做公开分享链接，`/s/*` 同理。
- cloudflared 转发来的请求和 agent 的请求都从 `127.0.0.1` 进入 app，所以**不能用「是否来自本机」判断请求是否可信**。需要区分时用 Access JWT（见 §12）。

### 备份

- `app.db`：litestream 持续复制到 R2
- `drive/`、`agent/`：每日 restic 到 R2
- **不备份 `codex/`**：恢复旧的 `auth.json` 等于拿已作废的 refresh token 去续期，会导致登录失效
- `agent-env/`、`runs/`、`uploads/` 不备份

### 发布

`deploy/deploy.sh` 依次执行：`git pull` → `uv sync` → `npm ci && npm run build` → `alembic upgrade head` → 重启 `pd-app` 和 `pd-runner`。

重启 runner 会中断正在进行的运行。runner 启动时把遗留的 `running` 运行标为 `failed`（原因：runner 重启），可以在界面上重试。

### 本地开发

- `backend/`：`uv run fastapi dev`
- runner（可选）：`uv run python -m app.runner`，使用本机的 Codex 登录。**不要把本机的 `auth.json` 拷到服务器。**
- `frontend/`：`npm run dev`，Vite 把 `/api` 代理到 `localhost:8000`

## 7. 数据模型

### 通用约定

- 主键：UUIDv7 字符串（Python 3.12 需第三方库）
- 所有表带 `created_at`、`updated_at`；用户数据软删除（`deleted_at`），回收站 30 天后清理
- 时间一律存 UTC（ISO 8601）；用户时区存在 settings 里
- 排序：`sort_key` 字符串，使用 fractional indexing。移动时由后端根据前后邻居生成新 key，只更新被移动的那一行。排序键只在所属容器内比较（同一清单或同一分组）
- SQLite pragma：`journal_mode=WAL`、`foreign_keys=ON`、`busy_timeout=5000`

### 时间字段规则

这是最容易出错的地方：

- **全天任务**：`is_all_day = true`，使用 `start_date` / `due_date`（DATE），`*_at` 为空
- **定时任务**：`is_all_day = false`，使用 `start_at` / `due_at`（UTC）+ `timezone`（IANA 名称），`*_date` 为空
- 不要用「当天 00:00」表示全天，换个时区看就错了

### 表

**settings**（单行）：`timezone`、`bark_url`、`default_reminder`、番茄钟参数（专注时长、短休息、长休息、长休息间隔、是否自动开始下一段）等。

**folders**：`name`、`sort_key`。

**lists**：`folder_id?`、`name`、`color`、`is_inbox`、`view_mode`（`list` / `kanban`）、`sort_key`、`archived_at?`。

**sections**（清单内的分组，在看板里就是列）：`list_id`、`name`、`sort_key`。见 §8.2。

**tasks**

| 字段 | 说明 |
|---|---|
| `list_id` | 所属清单 |
| `section_id?` | 所属分组（看板列），为空表示「未分组」 |
| `parent_id?` | 父任务（子任务） |
| `title`、`content` | 标题；正文为 Markdown |
| `status` | `open` / `done` / `wont_do` |
| `priority` | 0 无 / 1 低 / 3 中 / 5 高 |
| `is_all_day`、`start_date`、`due_date`、`start_at`、`due_at`、`timezone` | 见上面的时间字段规则 |
| `repeat_rule?` | RRULE 字符串 |
| `repeat_from` | `due`（按到期日）/ `completion`（按完成日） |
| `sort_key` | 排序 |
| `completed_at?` | 完成时间 |
| `estimated_pomos?` | 预估番茄数 |
| `assignee` | `me` / `agent` |
| `agent_state?` | `triaging` / `awaiting_decision` / `executing` / `awaiting_review`，见 §9.2 |
| `codex_thread_id?` | 当前关联的 Codex thread |

任务的工作目录固定为 `agent/tasks/<task-id>/`，不单独存字段。

**tags**、**task_tags**：标签及多对多关联。

**reminders**：`task_id`、`offset_minutes`（相对开始或到期时间）或 `fire_at`（绝对时间）、`next_fire_at`、`last_sent_at`。

**task_completions**：`task_id`、`occurrence`（被完成的那一次的日期）、`completed_at`。记录重复任务的完成历史。

**files**（云盘索引）：`path`（相对 `drive/`，唯一）、`is_dir`、`size`、`mime`、`sha256?`、`mtime`。索引可由扫描重建。

**task_attachments**：`task_id`、`file_id`。

**upload_sessions**：`target_path`、`size`、`chunk_size`、`received_chunks`、`expires_at`。

**ics_feeds**：`name`、`token`、`filters`（JSON：清单、标签、负责人、是否包含已完成）、`last_accessed_at?`。见 §8.5。

**focus_timer**（单行，当前的计时状态）：`mode`（`pomodoro` / `stopwatch`）、`phase`（`idle` / `focus` / `short_break` / `long_break`）、`task_id?`、`started_at`、`ends_at?`、`paused_at?`、`paused_seconds`、`cycle`（连续完成的番茄数，用于决定何时长休息）。见 §8.3。

**focus_sessions**（专注记录）：`task_id?`、`mode`、`started_at`、`ended_at`、`focus_seconds`（扣除暂停）、`status`（`completed` / `abandoned`）。

**agent_runs**

| 字段 | 说明 |
|---|---|
| `task_id` | 所属任务 |
| `kind` | `triage` / `execute` / `followup` / `scheduled` |
| `status` | `queued` / `running` / `waiting_auth` / `succeeded` / `failed` / `cancelled` |
| `prompt` | 本次输入 |
| `result` | JSON：triage 的结构化结论，或最终回复 |
| `commit_before`、`commit_after` | agent 家的 git 快照 |
| `error?` | 失败原因 |
| `started_at`、`finished_at` | |

## 8. 功能模块

### 8.1 待办

- **智能清单**是查询，不建表：收集箱、今天、明天、最近 7 天、已完成、回收站、指派给 agent。
- **重复任务**：完成时写一条 `task_completions`，按 `repeat_rule` 和 `repeat_from` 算出下一次，更新到期时间和提醒，任务保持 `open`。
- **提醒**：调度器每分钟扫描 `next_fire_at <= now` 的提醒，调用 Bark 后更新。Bark 参数：`url` 深链到任务；`group` 区分提醒和 agent 通知；提醒用 `level=timeSensitive`。
- **快速添加**：规则解析日期、时间、`#标签`、`!优先级`、`^清单`。不经过 agent，因为要求即时响应。

### 8.2 看板

看板是清单的另一种视图，和列表视图共用同一份数据：

- **列就是分组（sections）**。每个清单可以自定义分组：列表视图里显示为可折叠的小节，看板视图里显示为列。`section_id` 为空的任务归入「未分组」列。
- 每个清单记住自己的视图模式（`lists.view_mode`）。
- **拖动卡片**：跨列拖动改 `section_id`，列内拖动改 `sort_key`，两者走同一个接口 `POST /api/v1/tasks/{id}/move`（参数：目标清单、目标分组、前后邻居）。列表视图的拖拽也用这个接口。
- **列的操作**：新建、重命名、拖动排序、折叠、删除。删除一列时，其中的任务移到「未分组」。
- **卡片**：只显示顶层任务，展示优先级、日期、标签、子任务进度（如 2/5）。每列底部可以直接快速添加；已完成的任务折叠在列底部。
- **手机上**：列横向滚动并按列吸附，一屏一列；拖动用长按触发。
- **初版不做**：智能清单的看板（按日期、优先级等字段自动分列）。例外是「指派给 agent」的看板：按 `agent_state` 分列，随 M3 实现，只能查看、不能拖动，因为状态是由操作推动的。

### 8.3 番茄钟

- **两种模式**：番茄（专注和休息交替循环）和正计时。专注时可以关联一个任务，也可以不关联。
- **计时状态存在服务端**（`focus_timer`），客户端根据 `started_at`、`ends_at` 和暂停信息自己算剩余时间。手机和电脑看到的是同一个计时，关掉页面也不会丢。
- **到点提醒走 Bark，不依赖前端**。iOS 会挂起后台的 PWA，页面里的计时器靠不住。所以：
  - 开始一段计时时，在调度器里注册一个一次性任务，到点发 Bark（`level=timeSensitive`）并推进到下一阶段。
  - 暂停时撤掉这个任务，继续时按剩余时间重新注册。
  - app 重启时，根据 `focus_timer` 重新注册。
- **流程**：
  1. 专注结束：写一条 `completed` 的 `focus_sessions`，`cycle` 加一，进入短休息；每满设定数量的番茄改为长休息。
  2. 休息结束：回到空闲，或按设置自动开始下一个番茄。
  3. 中途放弃：记为 `abandoned`。
- **统计（初版）**：今天的番茄数和专注时长；任务详情里显示已专注的番茄数和时长，并对照 `estimated_pomos`。番茄数只算番茄模式里 `completed` 的记录，专注时长两种模式都算。
- **入口**：顶栏常驻一个迷你计时器；任务的右键菜单和详情页里可以「开始专注」；另有一个全屏专注页面。

### 8.4 云盘

- **以文件系统为准**，`files` 表只是索引。app 启动时和定时任务里各做一次对账扫描。
- 所有路径在服务端规范化，拒绝跳出 `drive/` 根目录（防 `..` 和符号链接）。
- **删除**：移到 `trash/` 并记录原路径，30 天后清理。
- **分片上传**（绕过 100MB 限制）：
  1. `POST /api/v1/drive/uploads` → 返回会话 id 和分片大小（≤ 50MB）
  2. `PUT /api/v1/drive/uploads/{id}/chunks/{n}` → 上传单个分片
  3. `GET /api/v1/drive/uploads/{id}` → 已收到哪些分片（断点续传）
  4. `POST /api/v1/drive/uploads/{id}/complete` → 合并、移到目标路径、写索引
- **下载与预览**支持 HTTP Range（视频拖动进度条需要）。预览类型：图片、PDF、Markdown、文本、音视频。
- 界面上有两个根目录：「我的云盘」（`drive/`）和「Agent」（`agent/`，只读）。agent 的产出可以一键「收进云盘」（复制到 `drive/`）。

### 8.5 日历订阅（ICS 导出）

把有日期的任务发布成 ICS 链接，供 iPhone 日历、Google 日历等订阅。同步是单向、只读的：在日历应用里的改动不会同步回来。

- **地址**：`GET /ics/{token}.ics`，每次请求实时生成。设置页可以建多个订阅（`ics_feeds`），每个有自己的筛选条件和 token。页面同时提供 `https://` 和 `webcal://` 两种链接，iOS 上点 `webcal://` 会直接弹出订阅对话框。
- **token 是唯一的防护**：至少 32 字节随机值，可以重新生成，旧链接立即失效。
- **响应头**：
  - `Content-Type: text/calendar; charset=utf-8`
  - `Cache-Control: no-store`，避免被 Cloudflare 缓存
  - 日历名用 `X-WR-CALNAME`；刷新间隔提示用 `REFRESH-INTERVAL` / `X-PUBLISHED-TTL`。Apple 会参考这个提示，Google 会忽略，大约半天到一天才刷新一次。
- 生成用 `icalendar` 库。

任务到 VEVENT 的映射。日历应用订阅时大多忽略 VTODO，所以统一用 VEVENT：

| 项目 | 规则 |
|---|---|
| 范围 | 有日期、未删除、不是 `wont_do` 的任务。默认不含已完成；包含时标题前加 `✓ ` |
| `UID` | `<task-id>@<域名>`，必须保持稳定，客户端才会更新而不是重复添加 |
| 全天任务 | `DTSTART;VALUE=DATE` 取 `start_date`（没有则取 `due_date`）；`DTEND` 取 `due_date`（没有则取 `start_date`）的次日，因为 ICS 的结束日期不包含当天 |
| 定时任务 | 时间一律输出 UTC。`start_at` 和 `due_at` 都有，就作为起止时间；只有其中一个，就以它为开始，默认时长 30 分钟 |
| 标题 / 正文 | `SUMMARY` 取标题；`DESCRIPTION` 取正文；`URL` 深链回任务 |
| 重复任务 | `repeat_from = due` 时输出 `RRULE`，从当前这次开始；`repeat_from = completion` 时下一次无法预知，只输出当前这次 |
| 提醒 | 不输出 `VALARM`。提醒统一走 Bark，避免重复通知 |

## 9. Agent

### 9.1 核心映射

- 任务 ↔ Codex thread ↔ 工作目录 `agent/tasks/<task-id>/`
- 同一任务的分析、执行、追问都恢复同一个 thread，上下文连续。
- 重复任务每次出现都开新 thread；需要跨次延续的信息写在工作目录的文件里（比如 `notes.md`）。**thread 是临时的，文件是长期的。**

### 9.2 生命周期

```
收集箱 → 分析中 → 待你决策 → 执行中 → 待验收 → 完成
         (agent)    (你)      (agent)    (你)
```

对应 `agent_state`：`triaging` → `awaiting_decision` → `executing` → `awaiting_review`，完成后清空。

- 只有你手动「派给 agent」或带特定标签的任务才会进入分析，不自动分析所有任务（订阅额度有限）。
- 分析结果以建议卡片展示，逐项采纳。初版一律需要你确认，之后再考虑对低风险字段（如标签）自动应用。
- 执行完成后进入「待验收」，界面展示 `commit_before..commit_after` 的 diff。
- agent 需要你做决定时，通过 MCP 创建一个 `assignee = me` 的子任务，走正常的提醒流程。
- **重复任务 + `assignee = agent` = 定时 agent**：到期时由调度器自动入队一个 `scheduled` 运行，不需要另做 cron。
- 「指派给 agent」智能清单可以用看板查看，按 `agent_state` 分列（§8.2）。

### 9.3 triage 输出

triage 运行用 output schema 约束最终输出：

```json
{
  "summary": "一句话复述要做什么",
  "verdict": "actionable | needs_decision | needs_info | merge_or_drop",
  "duplicates": ["<task-id>"],
  "priority": 3,
  "suggested_due": "2026-10-03",
  "tags": ["工作"],
  "subtasks": ["..."],
  "agent_can_do": ["agent 可以直接完成的部分"],
  "questions": ["需要你回答的问题"]
}
```

### 9.4 agent 的家

```
agent/                    git 仓库
├── AGENTS.md             长期指令：你的偏好、工作规范、如何使用 todo 工具
├── memory/               agent 自己维护的长期笔记
├── tools/                积累的可复用脚本
├── tasks/<task-id>/      每个任务的工作区（运行时的 cwd）
├── repos/                长期 clone 的代码仓库（被 .gitignore）
└── worktrees/<task-id>/  任务专用的 git worktree（被 .gitignore）
```

- 运行时 cwd 为 `tasks/<task-id>/`。Codex 会读取从 git 根目录到 cwd 路径上的 AGENTS.md，所以根目录的 AGENTS.md 每次运行都会生效。
- 每次运行前后 runner 各 commit 一次（`run <run-id>: before` / `after`），用于回滚和验收 diff。Codex 沙箱里 `.git` 是只读的，agent 自己无法提交，git 快照都由 runner 在沙箱外完成。
- 多个任务改同一个代码仓库时，各自使用 `worktrees/<task-id>/` 下的 worktree。agent 在 `repos/`、`worktrees/` 里能否 clone 和 commit 要实测；不行的话由 runner 代做 git 操作。
- `deploy/agent-home/` 提供初始的 AGENTS.md 与 .gitignore，首次启动时复制进来。

### 9.5 运行流程（runner）

1. 从 SQLite 领取一个 `queued` 运行，在事务里改为 `running`
2. 准备工作目录，git commit，记下 `commit_before`
3. 通过适配层启动或恢复 thread，cwd 为工作目录
4. 事件逐条追加到 `runs/<run-id>.jsonl`；app 的 SSE 接口读取这个文件推给前端
5. 结束后 git commit 记下 `commit_after`，写回结果，更新任务的 `agent_state`，发 Bark

并发默认为 1，可配置。runner 只保持**一个**常驻的 `AsyncCodex` 实例，并发任务是这个实例里的多个 thread。

### 9.6 todo MCP 工具（首批）

挂在 app 的 `/mcp`：

- `search_tasks(query, filters)`、`get_task(id)`：查询，用于去重和了解上下文
- `create_task(...)`：包括给你建「需要你决定」的任务
- `update_task(id, ...)`：只允许改标题、正文、标签、子任务、优先级、日期；不能把任务标记完成，不能删除

云盘不走 MCP：Codex 沙箱不限制读，agent 直接读 `drive/` 下的文件即可。

### 9.7 Codex 配置

Codex Python SDK（`openai-codex`）自带 Codex 程序，服务器上不需要另装 Codex CLI。runner 启动一个 app-server，登录凭据放在 `PD_CODEX_HOME`（生产环境为 `data/codex`）。配置全部由 runner 在代码里传入，不维护 config.toml 模板：

- **启动 app-server 时**（`CodexConfig`）：
  - `config_overrides` 注册 todo MCP server：`mcp_servers.todo.url="http://127.0.0.1:8000/mcp/"`，并设 `default_tools_approval_mode="approve"`。不设这一项，无人值守模式下每次 MCP 调用都会因为需要审批而失败。MCP 必须在这里注册，按 thread 传的 `config` 不会加载 MCP server（已实测）。
  - 环境变量加 `NO_PROXY=127.0.0.1,localhost`：机器上有 HTTP 代理时，Codex 连本机地址也会走代理，返回 502（已实测）。
- **每个 thread**：`approval_mode=deny_all`（不审批，越界的操作直接失败，由 agent 自己换办法），`cwd` 为任务工作区。
  - 分析（triage）：`sandbox=read_only`，只读不写。
  - 执行（M4）：`sandbox=workspace_write`，可写目录为 `agent/`、`agent-env/`；命令默认不联网，调研用 Codex 自带的网页搜索。
- **每个 turn**：分析用 `output_schema` 约束输出（schema 和提示词在 `backend/app/runner/prompts.py`）。

Codex 沙箱依赖 bubblewrap 和非特权 user namespace。KVM 虚拟化的 VPS 一般可用，OpenVZ/LXC 类的可能不行；Ubuntu 23.10 以后默认用 AppArmor 限制这个功能，可能需要额外配置。条件不满足时 Codex 启动会给出警告。

### 9.8 登录态运维

Codex 的 refresh token 只能用一次，每次续期都会轮换；多个进程共用同一份 `CODEX_HOME` 会互相作废（`refresh_token_reused`），严重时整条授权被吊销、需要手动重新登录。对策：

- 服务器单独执行 `codex login --device-auth`，不从其他机器复制 `auth.json`。
- `CODEX_HOME` 只给 runner 用，runner 只保持一个 app-server。
- 不从备份恢复 `codex/`。
- runner 识别到鉴权错误时，把当前和排队中的运行标为 `waiting_auth`（不算失败），发 Bark；重新登录后自动继续。
- 设置页提供「重新登录 Codex」：app 通过数据库给 runner 下指令（runner 本来就在轮询），runner 执行 `codex login --device-auth`，把验证链接和验证码写回数据库，页面上展示出来。`codex login` 一开始就会删除现有的 `auth.json`，所以这个按钮只在已掉线时可用。
- agent 不可用时，待办、云盘、提醒都不受影响。

### 9.9 适配层

runner 只通过 `codex_adapter.py` 使用 Codex：启动/恢复 thread、运行、事件流、鉴权检查。以后换成其他 agent，只替换这一层。

## 10. API 约定

- 对外接口：`/api/v1/*`，JSON；错误沿用 FastAPI 默认的 `{"detail": ...}`。
- MCP：`/mcp`。
- 日历订阅：`/ics/{token}.ics`，公开访问，不经过 Access（§8.5）。
- SSE：`GET /api/v1/agent/runs/{id}/events`，15 秒心跳。
- 前端客户端由 OpenAPI 生成（`npm run gen:api`），后端接口改动后要重新生成。
- 非 `/api`、`/mcp`、`/ics` 的未知路径回退到 `index.html`（SPA 路由）。

## 11. 里程碑

### M1：待办核心 + 上线

- [x] 目录重组：`backend/`、`frontend/`、`deploy/`
- [x] 数据模型与迁移：settings、folders、lists、sections、tasks、tags、reminders
- [x] 数据模型与迁移：focus_timer、focus_sessions
- [x] 任务增删改查、子任务、优先级、日期、标签、拖拽排序、回收站
- [x] 智能清单：收集箱、今天、明天、最近 7 天
- [x] 看板视图：分组即列、跨列拖动、列管理、手机端横向滚动
- [x] 番茄钟：番茄与正计时、服务端计时状态、Bark 到点提醒、基础统计
- [x] Bark 提醒（尚未用真实 Bark 地址验证）
- [x] systemd 服务、`deploy.sh`、cloudflared、litestream 的配置与[部署手册](deploy.md)
- [ ] 在 VPS 上实际上线

### M2：云盘

- [ ] 浏览、新建文件夹、重命名、移动、删除到回收站
- [ ] 分片上传、断点续传
- [ ] 下载与预览（支持 Range）
- [ ] 任务附件
- [ ] restic 备份

### M3：Agent 分析筛选

- [ ] 在 VPS 上确认 Codex 沙箱可用（本机 macOS 已跑通只读分析）
- [x] runner 进程、Codex 适配层、`agent_runs` 队列
- [x] todo MCP server
- [x] triage 与建议卡片
- [x] 「指派给 agent」看板（按 `agent_state` 分列）
- [x] 运行事件 SSE、运行记录查看器
- [x] 登录态运维：`waiting_auth`、Bark 告警、重新登录按钮（真实的设备码登录流程尚未实测）

### M4：Agent 执行 + 待办增强

- [ ] execute / followup 运行、agent 家的 git 快照、验收 diff
- [ ] 云盘里的「Agent」根目录、收进云盘
- [ ] 重复任务（含定时 agent）
- [ ] 自然语言快速添加
- [ ] 日历视图
- [ ] ICS 日历订阅（只依赖 M1，可以随时提前）

## 12. 后续加固（初版不做）

- **专用 `agent` 系统用户**：Codex 沙箱不限制读，要靠 Unix 权限挡住 `app.db`、含 Bark key 的配置文件、cloudflared 凭据。
- **app 校验 Access JWT**（`Cf-Access-Jwt-Assertion`）：cloudflared 和 agent 都从本机访问 app，只有 JWT 能区分两者。
- **`/mcp` 加 token**。
- **runner 不直接访问数据库**：改为通过 app 的内部接口领任务、回传事件，配合专用用户使用。
- **systemd 加固选项**：`ProtectSystem`、`ProtectHome`、`ReadWritePaths` 等。

## 13. 待定

- **VPS 配置**（磁盘、内存）：决定云盘是否需要尽早切到 R2，以及 agent 并发数。
- **公开分享链接**：是否需要。需要的话要加 `share_links` 表和 Access Bypass 策略。
- **以后可能的方向**：习惯打卡、完整统计、智能清单的看板（按字段自动分列）、订阅外部日历（导入 ICS）。
