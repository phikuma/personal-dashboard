# 架构设计

> 状态：M1–M6 的功能均已完成，电子工牌接口（§8.10）也已就绪。之后 agent 收窄：M5 的项目接力和 M4 的定时 agent 已撤掉（§9.10）。正在做网页聊天（M7，§9.12）。剩下只能在服务器上做的验证。实现中如有偏离，先改本文档再改代码。

## 1. 定位

一个自用的、部署在 VPS 上的「带事项管理的 Codex」：

- **待办**：嘀嗒清单式的任务管理（清单、看板、子任务、日期、重复、提醒），以及番茄钟。
- **云盘**：个人文件存储，可作为任务附件，agent 可读。
- **Agent**：由 Codex 驱动。单条任务可以让它「完善」：补细节、找关联任务、定优先级和截止日期，事情还是你自己做。另外是全库的知识层（总览、主题）和周报（§9.11），以及网页上的聊天框：随口查东西、安排日程（§9.12）。

事情由你自己推进。后台运行（完善、总览、周报）只读，给出结论由 runner 写回；聊天是你逐句指挥的，可以直接改待办。

### 非目标

- 多用户、权限体系
- 离线使用与多端同步
- 原生 App（手机上用 PWA）
- 双向日历同步（CalDAV）。日历只做单向的 ICS 导出（§8.5）
- 让 agent 自己推进事情：替你执行任务、定时执行、改文件。M4、M5 做过一版，已撤掉（§9.10），以后可能再考虑（§13）。聊天里改待办不算：每一步都是你说了它才做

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
| Agent 隔离 | Codex 只读沙箱（可联网） | agent 只读、只出结论，由 runner 写回；更多权限设计见 §12 |
| 云盘存储 | 本地磁盘，以文件系统为准 | agent 直接读、运维直接操作真实文件；存储层留抽象，以后可换 R2 |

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
│  ├─ /mcp：只读的 todo 工具（给 agent 用）
│  ├─ SSE：读取 runs/*.jsonl，推送 agent 运行事件
│  ├─ 调度器：提醒、番茄钟到点、云盘对账、知识层的夜间更新
│  └─ Bark 推送
└─ runner
   ├─ 从 SQLite 领任务，回写状态和结果
   ├─ 事件写入 runs/<run-id>.jsonl
   └─ AsyncCodex ──▶ runner 自己启动的 Codex app-server（ChatGPT 订阅）
      ├─ MCP ──▶ app /mcp
      └─ agent 执行的每条命令都在 Codex 只读沙箱里运行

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
│   │   ├── services/             # 业务逻辑：任务、重复、提醒、Bark、云盘、agent 队列、知识层、工牌……
│   │   └── runner/               # runner 入口：python -m app.runner
│   │       ├── main.py           # 领任务、运行、回写
│   │       ├── codex_adapter.py  # Codex 适配层，含 app-server 的环境变量和 -c 配置（换 agent 只改这里）
│   │       ├── library.py        # 全库 Agent：知识层、周报
│   │       ├── prompts.py        # 提示词与 output schema
│   │       └── workspace.py      # agent 的家
│   └── tests/
├── frontend/
│   └── src/
│       ├── components/ui/        # shadcn 组件
│       ├── components/layout/    # 整体布局、侧边栏
│       ├── features/             # 按领域：tasks / lists / tags / drive / agent / calendar / focus / knowledge / review / settings
│       ├── lib/api/              # 由 OpenAPI 生成的类型与客户端
│       ├── pages/                # 路由对应的页面
│       └── router.tsx
├── deploy/
│   ├── systemd/                  # pd-app、pd-runner，以及 pd-backup 的 service 和 timer
│   ├── deploy.sh                 # 拉代码、迁移、构建前端、装 agent 工具、重启服务
│   ├── app.env.example           # /etc/pd/app.env 模板
│   ├── cloudflared/              # tunnel ingress 示例
│   ├── litestream.example.yml    # SQLite → R2 备份
│   ├── backup/                   # restic 备份脚本与配置模板
│   └── agent-home/               # agent 家的初始内容（AGENTS.md、.gitignore）
└── docs/
    ├── ARCHITECTURE.md
    ├── deploy.md                 # 首次上线与日常发布手册
    └── codex-proxy.md
```

## 5. 技术栈

### 前端

- Vite + React + TypeScript，包管理用 npm
- Tailwind CSS v4 + shadcn/ui
- React Router（SPA 模式）
- TanStack Query：服务端状态、乐观更新
- Zustand：少量跨组件的客户端状态（目前只有云盘上传队列）
- dnd-kit：拖拽排序、看板跨列拖动（触屏上用长按触发，避免和页面滚动冲突）
- date-fns：日期处理
- openapi-typescript + openapi-fetch：从后端 OpenAPI 生成类型化客户端
- react-markdown：任务正文、agent 输出
- PWA（可安装到主屏幕，不做离线数据缓存）：尚未接入，计划用 vite-plugin-pwa

### 后端（app + runner）

- Python 3.12，uv
- FastAPI，**单个 uvicorn worker**（调度器在进程内，多 worker 会重复调度）
- SQLAlchemy 2.0（同步）+ Alembic；Pydantic v2 + pydantic-settings
- APScheduler：提醒扫描、番茄钟到点、知识层的夜间更新
- python-dateutil：RRULE 计算
- httpx：调用 Bark
- MCP 官方 Python SDK：todo MCP server，挂在 FastAPI 上
- `openai-codex`（`AsyncCodex`）：runner 驱动 Codex
- pytest，ruff

### 服务器上需要安装

- uv、node + npm（构建前端）
- bubblewrap（Codex 沙箱；Codex 本身随 Python SDK 安装）
- git（agent 的家）、ripgrep、pandoc、poppler-utils（给 agent 用）

## 6. 部署

### 服务

| 服务 | 说明 |
|---|---|
| cloudflared | ingress 指向 `http://localhost:8000` |
| pd-app | uvicorn（`backend/.venv`），只监听 `127.0.0.1:8000`，单 worker |
| pd-runner | `python -m app.runner`，自己启动 Codex app-server |
| pd-backup（timer） | 每天用 restic 备份，见下文 |

初版这些服务都用同一个系统用户 `pd` 运行。

### 数据目录

```
data/
├── app.db         SQLite
├── drive/         云盘根目录（真实文件树）
├── trash/         云盘回收站
├── uploads/       分片上传临时目录
├── agent/         agent 的家（见 §9.4）
├── agent-env/     agent 用的工具（部署脚本装的 py/）与 uv、npm 等的缓存目录
├── runs/          agent 运行事件日志 <run-id>.jsonl
└── codex/         CODEX_HOME：Codex 登录凭据与会话
```

### Cloudflare 相关

- Tunnel + Access 保护整个域名。Access 会话时长设长一些（如 1 个月），减少 PWA 里 fetch 被登录重定向打断；前端遇到这类失败时提示刷新页面。
- 免费计划单个请求体上限 100MB，因此云盘上传必须分片（§8.4）。
- 源站约 100 秒没有数据会被断开（524），因此 SSE 每 15 秒发一次心跳注释。
- `/ics/*`（日历订阅，§8.5）必须配置 Access Bypass 策略：日历应用无法完成 Access 登录，Google 日历还是从它自己的服务器拉取。如果做公开分享链接，`/s/*` 同理。
- `/api/v1/badge/*`（电子工牌，§8.10）用单独的 Access Application，策略为 Service Auth，工牌带 service token 访问。
- cloudflared 转发来的请求和 agent 的请求都从 `127.0.0.1` 进入 app，所以**不能用「是否来自本机」判断请求是否可信**。需要区分时用 Access JWT（见 §12）。

### 备份

- `app.db`：litestream 持续复制到 R2
- `drive/`、`agent/`（周报和主题 wiki，以及 M5 留下的产出）：每天用 restic 备份到 R2（systemd timer），保留 7 天、4 周、6 个月的快照
- **不备份 `codex/`**：恢复旧的 `auth.json` 等于拿已作废的 refresh token 去续期，会导致登录失效
- `agent-env/`、`runs/`、`uploads/` 不备份

### 发布

`deploy/deploy.sh` 依次执行：`git pull` → `uv sync` → `alembic upgrade head` → `npm ci && npm run build` → 在 `agent-env/py` 装 agent 用的文档工具 → 重启 `pd-app` 和 `pd-runner`。

从 M5 版本升级的服务器要先停用 `pd-codex`（[部署手册](deploy.md)「停用 pd-codex」）：它还在运行的话，脚本在 `git pull` 之后直接退出，因为两个 app-server 共用一个 `CODEX_HOME` 会互相作废登录（§9.8）。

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

**lists**：`folder_id?`、`name`、`color`、`is_inbox`、`view_mode`（`list` / `kanban`）、`knowledge_scope`（`work` / `personal` / `excluded`，§9.11，M6）、`sort_key`、`archived_at?`。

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
| `completed_at?` | 关闭时间：标记完成或放弃时记录，重新打开时清空 |
| `estimated_pomos?` | 预估番茄数 |
| `assignee` | 遗留列，恒为 `me`，接口里已去掉。它在 CHECK 约束里，原生 `DROP COLUMN` 删不掉；改用批量重建 `tasks` 的话，开着外键会级联删掉子表的数据，所以留着（§9.10） |
| `knowledge_at?` | 知识层上次处理这条任务的时间（§9.11） |

任务的工作目录固定为 `agent/tasks/<task-id>/`，不单独存字段。

**tags**、**task_tags**：标签及多对多关联。

**reminders**：`task_id`、`offset_minutes`（相对开始或到期时间）或 `fire_at`（绝对时间）、`next_fire_at`、`last_sent_at`。

**task_completions**：`task_id`、`occurrence`（被完成的那一次的日期）、`completed_at`。记录重复任务的完成历史。

**files**（云盘索引）：`path`（相对 `drive/`，未删除的行里唯一）、`is_dir`、`size`、`mime`、`mtime`、`inode`、`deleted_at?`、`trash_key?`。

- 以文件系统为准，索引的作用是给文件一个稳定的 id（附件引用它），并支持按名称搜索。
- 对账扫描时，如果一个路径消失、另一个路径出现且 inode 相同，就当作移动，id 不变。这样在 ssh 里改名，附件也不会丢。
- 删除进回收站时，整棵子树的行都打上同一个 `deleted_at`，`trash_key` 指向被删的那一层；恢复时一起清掉。

**task_attachments**：`task_id`、`file_id`。文件被彻底删除时连带删除。

**upload_sessions**：`dir`、`name`、`size`、`chunk_size`、`received`（已收到的分片序号）、`expires_at`。

**ics_feeds**：`name`、`token`、`filters`（JSON：清单、标签、是否包含已完成）、`last_accessed_at?`。见 §8.5。

**focus_timer**（单行，当前的计时状态）：`mode`（`pomodoro` / `stopwatch`）、`phase`（`idle` / `focus` / `short_break` / `long_break`）、`task_id?`、`started_at`、`ends_at?`、`paused_at?`、`paused_seconds`、`cycle`（连续完成的番茄数，用于决定何时长休息）。见 §8.3。

**focus_sessions**（专注记录）：`task_id?`、`mode`、`started_at`、`ended_at`、`focus_seconds`（扣除暂停）、`status`（`completed` / `abandoned`）。

**conversations**（聊天会话，§9.12）：`title`、`task_id?`（从任务发起时记下，任务删除后置空）、`thread_id?`（对应的 Codex thread）。

**agent_runs**

| 字段 | 说明 |
|---|---|
| `task_id?` | 所属任务；全库 Agent 和聊天的运行为空 |
| `conversation_id?` | 聊天运行所属的会话（§9.12），删除会话时一起删 |
| `kind` | `refine`（§9.2），`knowledge` / `report`（§9.11），`chat`（§9.12）；旧的 `triage`、`execute`、`followup`、`scheduled`、`deliver` 只留在历史记录里（§9.10） |
| `status` | `queued` / `running` / `waiting_auth` / `succeeded` / `failed` / `cancelled` |
| `message?` | 聊天里你发的这条消息；全库运行的类别：知识层是 `refresh` / `incremental`，周报是 `personal` / `work`；旧运行里是派活时附的话 |
| `prompt` | 发给 Codex 的完整输入 |
| `result` | JSON：结构化结论（§9.3、§9.11） |
| `occurrence?` | 周报对应那一周的周一，同类周报同一周只能有一个进行中的运行；旧的定时运行用它记对应的那一次 |
| `thread_id?` | 这次运行用的 Codex thread |
| `error?` | 失败原因 |
| `started_at`、`finished_at` | |

## 8. 功能模块

### 8.1 待办

- **智能清单**是查询，不建表：收集箱、今天、明天、最近 7 天、已完成、回收站。
- **重复任务**：见下文。
- **提醒**：调度器每分钟扫描 `next_fire_at <= now` 的提醒，调用 Bark 后更新。Bark 参数：`url` 深链到任务；`group` 区分提醒和 agent 通知；提醒用 `level=timeSensitive`。
- **快速添加**：见下文。不经过 agent，因为要求即时响应。

#### 重复任务

- `repeat_rule` 存不带 `DTSTART` 的 RRULE，比如 `FREQ=WEEKLY;BYDAY=MO,WE`。任务必须有日期才能设置重复。
- 同一个任务行代表整个系列，列表里只显示当前这一次；日历视图会推算出以后的几次（§8.6）。
- **完成**（`status` 改为 `done`）时：
  1. 写一条 `task_completions`，`occurrence` 是当前这一次的日期。
  2. 算下一次：
     - `repeat_from = due`：从当前这一次往后找。逾期的任务会跳过已经过去的日子：全天任务落到今天或以后，定时任务落到现在之后，不用一次次补勾。
     - `repeat_from = completion`：从完成的那天往后找，定时任务保留原来的钟点。
     - 定时任务按任务自己的时区展开，跨夏令时也不会错位。
  3. 开始日期和到期日期一起平移，保持原来的间隔。
  4. 任务保持 `open`；下面已完成的子任务恢复成未完成；提醒重新计算。
  5. 规则里的 `COUNT` / `UNTIL` 用完了，就是真正的完成。
- 标记为 `wont_do` 结束整个系列。
- 前端只提供几种常用规则（每天、每个工作日、每周几、每月几号、每年、每 N 天/周/月），「按完成日」只搭配简单的间隔规则。

#### 快速添加

输入时实时识别，识别到的部分在输入框下方显示为标签，点 × 可以取消识别，剩下的文字作为标题。在前端解析：

| 写法 | 例子 |
|---|---|
| 日期 | 今天、明天、后天、周五、下周一、下周、3天后、10月5日、10/5、2026-10-05 |
| 时间 | 下午3点、晚上8点半、9:30、15:00（有时间就是定时任务，否则是全天） |
| 重复 | 每天、每个工作日、每周一、每月15号、每年 |
| 标签 | `#工作`，没有的标签会自动新建 |
| 优先级 | `!高`、`!中`、`!低` |
| 清单 | `^家庭`，按名称前缀匹配已有清单 |
| agent | `@agent`：建好后让 agent 完善（重复任务也一样） |

### 8.2 看板

看板是清单的另一种视图，和列表视图共用同一份数据：

- **列就是分组（sections）**。每个清单可以自定义分组：列表视图里显示为可折叠的小节，看板视图里显示为列。`section_id` 为空的任务归入「未分组」列。
- 每个清单记住自己的视图模式（`lists.view_mode`）。
- **拖动卡片**：跨列拖动改 `section_id`，列内拖动改 `sort_key`，两者走同一个接口 `POST /api/v1/tasks/{id}/move`（参数：目标清单、目标分组、前后邻居）。列表视图的拖拽也用这个接口。
- **列的操作**：新建、重命名、拖动排序、折叠、删除。删除一列时，其中的任务移到「未分组」。
- **卡片**：只显示顶层任务，展示优先级、日期、标签、子任务进度（如 2/5）。每列底部可以直接快速添加；已完成的任务折叠在列底部。
- **手机上**：列横向滚动并按列吸附，一屏一列；拖动用长按触发。
- **初版不做**：智能清单的看板（按日期、优先级等字段自动分列）。M3 的「指派给 agent」看板已随定时 agent 撤掉（§9.10）。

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

**以文件系统为准**：`data/drive/` 就是真实的文件树，ssh 上去、agent 在沙箱里都能直接用 `ls`、`rg`、脚本处理。`files` 表只是索引（§7）。

- **两个根目录**：「我的云盘」（`drive/`，可读写）和「Agent」（`agent/`，只读，隐藏 `.git`）。
- **路径安全**：所有路径在服务端规范化。拒绝绝对路径和 `..`；解析符号链接后必须仍在根目录内。文件名不能含 `/` 和 NUL，不能是 `.`、`..`，不超过 255 字节。
- **操作**：新建文件夹、重命名、移动、删除（进回收站），界面上可以多选。
  - 重命名、移动遇到重名时报冲突，由界面提示。
  - 上传、收进云盘遇到重名时自动改成 `名字 (1).ext`。
- **回收站**：删除的文件或文件夹移到 `trash/<id>/`。
  - 可以恢复到原路径，原路径被占用时自动改名。
  - 可以彻底删除、清空；30 天后自动清理。
- **对账**：app 启动时和之后每 10 分钟扫描一次 `drive/`，补上外部新增的，删掉已经消失的，按 inode 识别外部的移动。app 自己的操作即时更新索引。
- **分片上传**（绕过 Cloudflare 的 100MB 限制）：分片 10MB，前端 3 路并发。
  1. `POST /api/v1/drive/uploads`（目标文件夹、文件名、大小）→ 会话 id、分片大小、已收到的分片
  2. `PUT /api/v1/drive/uploads/{id}/chunks/{n}`：请求体就是这一片的原始字节
  3. `GET /api/v1/drive/uploads/{id}`：查已收到哪些分片，用于断点续传
  4. `POST /api/v1/drive/uploads/{id}/complete`：校验大小，移到目标位置，写索引
  - 分片直接写进 `uploads/<id>.part` 的对应偏移，最后不用再合并。会话 24 小时过期，由定时任务清理。
  - 断点续传：前端按「文件名 + 大小 + 修改时间」记住会话 id。刷新页面后重新选同一个文件，就从断点接着传。
  - 可以拖入整个文件夹，按原来的目录结构上传。
- **下载与预览**：`GET /api/v1/drive/raw?root=&path=`，支持 HTTP Range（视频拖动进度条需要）；加 `download=1` 时按附件下载。
  - 图片、PDF、音视频直接用这个地址预览。
  - Markdown 渲染后显示；文本和代码显示前 1MB。
- **收进云盘**：把 Agent 根目录下的文件或文件夹复制到云盘，默认放到 `Agent 产出/`。
- **搜索**：按文件名搜索，走索引。
- **任务附件**：任务详情里可以从云盘选文件，也可以直接上传（放进 `附件/`）。移除附件不会删除文件。agent 运行时，提示词里会列出附件的绝对路径，由 agent 直接读取（§9.6）。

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

筛选条件（`filters`）：`list_ids`、`tag_ids`（为空表示不限）、`include_done`。多个条件同时满足才输出。

管理接口：`/api/v1/ics-feeds` 的增删改查，加 `POST /api/v1/ics-feeds/{id}/rotate` 重新生成 token。

### 8.6 日历视图

- 入口在侧边栏，路由 `/calendar`。有月视图和周视图：
  - 月视图：每天一格，列出当天的任务，放不下时显示「+N」。
  - 周视图：顶部一行放全天任务，下面是按小时排的时间轴，放定时任务。
- 跨多天的任务（有开始日期和到期日期）在月视图里每一天都显示。
- 重复任务：当前这一次是真实的任务；以后的几次由服务端推算，半透明显示，点开进入同一个任务。只推算 `repeat_from = due` 的任务，按完成日重复的下一次无法预知。
- 拖动任务到另一天就是改日期，时长不变；推算出来的几次不能拖。
- 手机上默认显示月视图的紧凑版：格子里只画圆点，选中一天后在下方列出当天的任务。
- 接口：`GET /api/v1/calendar?start=YYYY-MM-DD&end=YYYY-MM-DD`（按用户时区，左闭右开），返回 `{task, projected}` 的数组。推算的条目里，`task` 的日期字段已经换成那一次的日期。

### 8.7 从嘀嗒清单导入

- **入口**：设置页的「从嘀嗒清单导入」，上传嘀嗒清单或 TickTick 导出的备份 CSV。先预览（`dry_run`，什么都不写），确认后才真正导入。
- **接口**：`POST /api/v1/import/dida?dry_run=`，multipart 字段 `file`。
- **对应关系**：

  | 嘀嗒 | 这里 |
  |---|---|
  | 文件夹、清单 | 按名字匹配，没有就新建；`Inbox` 进收集箱 |
  | 看板列（Column Name） | 清单下的分组，按 Column Order 排；子任务不带分组 |
  | 标签、优先级（0/1/3/5） | 原样 |
  | 状态 0 / 2 / -1 | `open` / `done` / `wont_do`，完成时间照搬 |
  | 创建时间 | 照搬 |
  | 列表顺序 | 照搬（接在已有任务后面） |
  | 全天任务 | 按任务时区换成本地日期。嘀嗒全天区间的结束点是最后一天之后的零点，导入时减一天 |
  | 定时任务 | 起止相同时只保留到期时间 |
  | 提醒（`-PT15M`、`P0DT9H0M0S` 这类时长） | 换成「提前多少分钟」：定时任务相对开始时间；全天任务相对当天零点，再折算到 09:00 这个锚点 |
  | 重复规则 | 去掉嘀嗒私有的 `TT_*` 字段后按 RRULE 校验，认不出的去掉并给出提示 |
  | 笔记（`Kind = NOTE`） | 当普通任务导入 |

- **已经过去的提醒**：导入时直接记为已发送，否则导入瞬间会补发一堆 Bark 推送。
- **附件**：附件在嘀嗒服务器上，导出里没有，只把 `![file](...)`、`![image](...)` 换成 `📎 / 🖼 文件名`。
- **长标题**：超过 500 字的标题截成前 100 字，全文放进描述。
- **去重**：按「标题 + 创建时间」计数匹配，库里已有几条就跳过文件里的前几条，所以同一份备份导两次不会重复。
  - 按条数而不是按有无匹配，是因为嘀嗒的重复任务每完成一次就留一条标题和创建时间都一样的记录，这些都要保留。
  - 子任务的父任务如果被跳过，就挂到库里已有的那条上。

### 8.8 回顾

- **入口**：侧边栏「回顾」，路由 `/review`。
  - 按周看，一周从周一开始，默认本周，可以往前翻。
  - 查看的周记在网址里（`?week=YYYY-MM-DD`，这一周的任意一天都行），刷新后不变。
- **页面**：
  - 顶部四个数字：完成、专注、新建、Agent 运行次数，下面是按清单的分布。
  - 再往下按天列出这一天：完成的任务、重复任务的每一次、放弃的任务、按任务拆开的专注时长、结束的 Agent 运行。
  - 点任意一项打开任务详情。
- **接口**：`GET /api/v1/review?start=YYYY-MM-DD&end=YYYY-MM-DD`，按用户时区，左闭右开，最长 366 天。
- **统计口径**：
  - **完成**：状态为已完成、且 `completed_at` 落在范围内的任务，加上 `task_completions` 里的记录（重复任务每完成一次，任务本身会推进到下一次，完成记录只在这张表里）。两者不会重复计算：序列走完的最后一次，不写 `task_completions`。
  - **放弃**：单独列出，不计入清单分布。
  - **专注**：只算完成的专注记录，和番茄钟页面的统计一致。
  - **Agent**：只算已结束的运行（成功、失败、取消），按结束时间归日。
  - **已删除的任务**：不计入。

#### 周报（M6）

- **两种周报，都手动生成**：回顾页顶部两个按钮。
  - **个人回顾**：给自己看，写做了什么、卡在哪、下周打算。包含「工作」和「个人」两类清单。
  - **工作周报**：能直接交出去，按主题（项目）分组，措辞正式。只包含「工作」类清单。
- **生成**：由全库 Agent 生成（§9.11），运行类型为 `report`。
  - 输入：这一周的回顾数据、所属主题、下周到期的任务，以及上一份同类周报（用来写「上周说要做的，做了没有」）。
  - 输出：Markdown，显示在回顾页上，可以复制、重新生成。同时存成 `agent/global/reports/2026-W40-回顾.md`、`2026-W40-工作.md`。
- **模板**：两种周报各一份模板，在设置页编辑（存数据库），生成时放进提示词。默认模板随代码提供。

### 8.9 总览（M6）

总览让你一眼看出最近的主线是什么。入口在侧边栏「回顾」的上方，路由 `/overview`。

- **主题图谱**，默认看最近一个月，可以切到 2 周或 3 个月：
  - **节点**：一个主题。大小按窗口内的活跃度算，活跃度包括完成数、新建数、专注时长和 Agent 运行，越近的权重越高。窗口内没有动静的主题缩小、变灰。颜色区分「工作」和「个人」。
  - **连线**：窗口内同时属于两个主题的任务数。
  - 点节点进入主题页。
- **旁边的「最近的主线」榜**：活跃度前 5 到 8 个主题。每个主题显示近 12 周的活跃曲线、一句话现状和未完成数。
- **主题页** `/topics/:id`：
  - 来龙去脉摘要、现状、未完成事项；
  - 按时间排列的任务，可以手动移除或加入；
  - 定义这个主题的实体；
  - 局部图：和它相连的主题。
- **实体网络不做主视图**：验证时实体网络画出来是一团毛线（196 个节点），只在主题页里列出实体。
- **手机**：以「最近的主线」榜为主，图谱放在下面，可以拖动和缩放。
- **接口**：`GET /api/v1/overview?window=30`，返回主题、活跃度（按周）、连线；`GET /api/v1/topics/{id}`。活跃度由后端从回顾的同一批数据（§8.8）按主题汇总。

### 8.10 电子工牌

FoloToy AI Passport（ESP32-C3）做的电子工牌，通过 Wi-Fi 直连本应用：显示名片、当前状态和「今天」的待办，在工牌上勾选完成、切换状态。工牌固件与同步协议在本仓库之外（`super/ai-passport` 的 `feature/badge` 分支、`super/badge-protocol`）。

- **鉴权**：工牌不能完成邮箱验证码登录。在 Access 里为 `/api/v1/badge/` 建单独的 Application，策略 Action 选 **Service Auth**，包含一个 service token；工牌每个请求带 `CF-Access-Client-Id` / `CF-Access-Client-Secret`。app 本身不再鉴权（同 §2）。
- **`GET /api/v1/badge/snapshot`**：工牌要显示的全部内容，序列化后 ≤ 4096 字节。
  - `profile`：`settings.badge_name/title/org/url`，没配置的字段为空串，工牌用自己的默认值。
  - `status`：`settings.badge_status`；番茄钟处于未暂停的专注阶段时，覆盖为 `focus`，`until` 为 `ends_at`。可选状态是固定的一组（available / focus / meeting / lunch / away）。
  - `todos`：「今天」智能清单（§8.1，含逾期）里的顶层任务，按优先级、到期时间排序，最多 20 条；标题按 UTF-8 字节截断到 69 字节。放不下 4096 字节时从末尾丢弃。
  - `tz_min`：设置里时区当前的 UTC 偏移（分钟），工牌据此显示本地时间。
  - `etag`：以上内容的哈希。请求带 `If-None-Match` 且一致时返回 304。
- **`POST /api/v1/badge/ops`**：工牌离线时产生的操作，`{"ops": [...]}` → `{"accepted": [op_id...]}`。
  - 按 `op_id` 幂等：处理过的记在 `badge_ops` 表里，再次上传只回 accepted，不重复执行。
  - `todo.done`：走和网页勾选同一条路径（`services.tasks.apply`），重复任务照常顺延；`done=false` 重新打开。任务不存在或已删除时也 accepted 并丢弃，否则它会永远卡在工牌上。
  - `status.set`：写 `settings.badge_status`，未知的 key 忽略。
- **表**：`badge_ops`：`op_id`（主键）、`created_at`。settings 加 `badge_name`、`badge_title`、`badge_org`、`badge_url`、`badge_status`。

## 9. Agent

### 9.1 核心映射

- 任务 ↔ 工作目录 `agent/tasks/<task-id>/`（运行时的 cwd）
- **后台运行每次都新开一个 Codex thread**，不恢复旧 thread，也不建 Codex 项目。上一次完善的结论已经写进任务（描述里「—— Agent 补充」那一段），下次完善时随任务一起读到。只有聊天会恢复 thread：一个会话一个 thread（§9.12）。
- **沙箱一律只读**：agent 不写文件。后台运行也不改待办，按 output schema 给出结论，由 runner 写回：完善写任务（§9.2），全库 Agent 写数据库和 `agent/global/`（§9.11）。聊天通过 MCP 的写工具改待办（§9.6、§9.12）。

### 9.2 完善（`refine`）

事情你自己做，细节交给 agent。在任务详情点「让 Agent 完善」，或者快速添加时带上 `@agent`（重复任务也一样）。只在你手动发起时运行，不自动处理所有任务（订阅额度有限）。agent 做这些事：

- 补充细节：从关联任务、主题、附件里理出的背景，资料要点和来源链接，做到什么算完成；
- 找关联任务：重复、前置、后续、相关；
- 定优先级、截止日期、标签，拆子任务；
- 列出只有你能回答的问题。

结果由 runner 写回任务：

- 你没设过的字段（无优先级、无截止日期、无标签）直接填上。标签只自动用已有的，新标签作为建议。
- 你已经设过、它有不同意见的，显示成建议，点「采纳」才改。
- 描述和子任务只往后加。补充的细节和关联任务写成描述末尾的一段，以「—— Agent 补充」开头；再次完善时替换这一段，你改过的话就另起一段。
- 结果卡片里每一项都能撤销，前提是这个字段还是 agent 写的值；子任务只撤销还没完成的。
- 不发 Bark，结果就在任务上。

| kind | 什么时候 | thread | 沙箱 |
|---|---|---|---|
| `refine` | 让 Agent 完善 | 新开 | 只读，可联网 |
| `knowledge` / `report` | 刷新总览、每晚增量、生成周报（§9.11） | 每次调用新开 | 只读，可联网 |
| `chat` | 聊天里发一条消息（§9.12） | 恢复会话的 thread | 只读，可联网；MCP 可写 |

- 同一条任务同时只能有一个进行中（排队、运行、`waiting_auth`）的运行，重复发起返回 409。
- 旧版的运行只留在历史记录里，可以查看，不能再发起：`triage`（M3 的分析）、`execute` / `followup`（交给 Agent、追问）、`scheduled`（定时 agent）、`deliver`（客户端交付）。见 §9.10。

### 9.3 运行输出

每种运行都用 output schema 约束最终输出，schema 和提示词在 `backend/app/runner/prompts.py`。全库 Agent 的输出见 §9.11。

完善（`refine`）：

```json
{
  "summary": "一句话复述要做什么",
  "details": "补充到描述里的纯文本：背景、要点和来源链接、完成标准；可以为空",
  "related": [{"task_id": "…", "relation": "duplicate | before | after | related", "reason": "…"}],
  "priority": 3,
  "due": "2026-10-03",
  "tags": ["工作"],
  "subtasks": ["…"],
  "questions": ["需要你回答的问题"],
  "notes": "优先级和截止日期的判断依据"
}
```

runner 保存结果时，给 `related` 补上任务标题（找不到的丢掉），另加 `applied`，记录实际写进任务的内容：`priority`、`due_date`、`tag_ids`、`subtask_ids`、`content_block`。前端靠它区分「已补充」和「建议」，并实现撤销。

旧运行的结果结构（`triage`、执行类的报告）保留在 `app/schemas/agent.py`，只用于显示历史记录。M5 时完善结果还带一个 `handoff`（建不建议整件交出去），迁移时已从旧结果里删掉。

### 9.4 agent 的家

```
agent/                    git 仓库（只为让 AGENTS.md 生效）
├── AGENTS.md             长期指令：只读的工作守则、todo 工具和读文档的工具
├── tasks/<task-id>/      完善时的 cwd
├── chat/                 聊天时的 cwd（§9.12）
└── global/               全库 Agent 的工作区：wiki/、reports/，由 runner 写入（§9.11）
```

- runner 启动时（`workspace.py`）：没有 `.git` 就 `git init`；从 `deploy/agent-home/` 复制缺少的文件（AGENTS.md、.gitignore）；建好 `tasks/`，以及数据目录下的 `runs/`、`agent-env/`。
- Codex 会读取从 git 根目录到 cwd 路径上的 AGENTS.md，所以根目录要是 git 仓库，它的 AGENTS.md 才会在 `tasks/<task-id>/` 里生效。仓库里不做提交，也没有快照。
- 只复制缺少的文件：`deploy/agent-home/AGENTS.md` 改了以后，服务器上已有的 `data/agent/AGENTS.md` 要手动替换（[部署手册](deploy.md)「停用 pd-codex」）。
- M5 留下的 `HANDOFF.md`、`NOTES.md` 和产出文件还在各自的任务目录里，在云盘的「Agent」根目录能看到，需要的可以收进云盘（§8.4）。

### 9.5 运行流程（runner）

1. 从 SQLite 领取一个 `queued` 运行，在事务里改为 `running`
2. 准备工作目录，拼提示词：任务、子任务、附件的绝对路径、云盘根目录、已有的标签和清单，以及所属主题的上下文（§9.11）
3. 通过适配层新开一个只读 thread，跑一个 turn，cwd 为工作目录；超过 `PD_AGENT_TURN_TIMEOUT`（默认 900 秒）算失败
4. 事件逐条追加到 `runs/<run-id>.jsonl`（token 增量不写）；app 的 SSE 接口读取这个文件推给前端
5. 结束后（包括失败和取消）按 schema 校验输出，写回结果；完善同时把结果应用到任务（§9.2）

- 取消：排队中的直接取消；运行中的记下请求，runner 轮询到后中断 turn。
- Bark 只在两种情况推送：Codex 登录失效（§9.8），以及手动「刷新总览」跑完（§9.11）。

以上是后台运行（完善、全库 Agent）。聊天的流程见 §9.12：恢复会话的 thread、不用 schema、回复流式写进事件文件。

后台运行的并发默认为 1（`PD_AGENT_CONCURRENCY`），聊天另有自己的名额（`PD_CHAT_CONCURRENCY`，默认 2），两边互不占用。runner 只保持**一个** `AsyncCodex` 实例（也就是一个 app-server），并发运行是这个实例里的多个 thread。

### 9.6 todo MCP 工具

挂在 app 的 `/mcp`，只在本机访问：

- 读：`search_tasks(query, filters)`、`get_task(id)`：查询，用于去重和了解上下文。`search_tasks` 可以按状态、完成时间、清单筛选
- 读：`review(start, end)`、`list_topics`、`get_topic(id)`：回顾数据和主题（§9.11）
- 写（给聊天用，§9.12）：`create_task(title, …)`：可以指定清单名、父任务、全天的 `due_date` 或带时区偏移的 `due_at`、优先级、标签名；`update_task(task_id, …)`：改标题、描述、日期（也可以清空）、优先级、标签，以及状态（完成、放弃、重新打开；重复任务完成时照常顺延）。不能删除任务。

「不纳入」的清单（§9.11）对所有工具都不可见，也不能在里面建任务。

MCP server 在 app-server 启动时注册，所有 thread 都看得到写工具（§9.7）。完善和全库 Agent 靠提示词约束「不要调用 create_task、update_task」，结果仍由 runner 写回。M5 的 `deliver` 已去掉（§9.10）。

云盘不走 MCP：Codex 沙箱不限制读，提示词里给出云盘根目录和任务附件的绝对路径，agent 直接读；`get_task` 也返回附件路径。agent 写不了任何文件（只读沙箱）。

### 9.7 Codex 配置

Codex Python SDK（`openai-codex`）自带 Codex 程序，服务器上不需要另装 Codex CLI。runner 自己启动一个 app-server，登录凭据放在 `PD_CODEX_HOME`（生产环境为 `data/codex`）。配置全部由 runner 在代码里传入（`codex_adapter.py` 的 `codex_env`、`codex_overrides`），不维护 config.toml 模板：

- **启动 app-server 时**（`CodexConfig`）：
  - `config_overrides` 注册 todo MCP server：`mcp_servers.todo.url="http://127.0.0.1:8000/mcp/"`，并设 `default_tools_approval_mode="approve"`。不设这一项，无人值守模式下每次 MCP 调用都会因为需要审批而失败。MCP 必须在这里注册，按 thread 传的 `config` 不会加载 MCP server（已实测）。
  - 同样在这里打开网页搜索：`web_search="live"`（已实测）。
  - 环境变量加 `NO_PROXY=127.0.0.1,localhost`：机器上有 HTTP 代理时，Codex 连本机地址也会走代理，返回 502（已实测）。uv、npm、pip 的缓存目录指向 `agent-env/`；`agent-env/py/bin` 放在 `PATH` 最前面（读文档的工具，见下文）。
- **每个 thread**：每次新开，`sandbox=read_only`，`approval_mode=deny_all`（不审批，越界的操作直接失败，由 agent 自己换办法），`cwd` 为工作区。
- **每个 turn**：传完整的 `sandboxPolicy`：`{"type": "readOnly", "networkAccess": true}`，让命令也能联网。SDK 的 `sandbox=` 预设没有联网开关，所以适配层直接调用 SDK 内部的 `_start_turn`（SDK 版本由 `uv.lock` 锁定，由测试覆盖）。同时传 `output_schema` 约束输出（聊天不传，§9.12）。
- **模型**：所有运行（完善、聊天、知识层、周报）都固定用 `gpt-5.6-sol`，effort 为 `high`，写死在 `codex_adapter.py` 的 `MODEL`、`EFFORT`。开 thread 和恢复 thread 时都传 `model`；不传的话用的是账号在 Codex 里的默认模型（当时是 `gpt-6-astra`）。
- **读文档**：服务器预装 `poppler-utils`（pdftotext）和 `pandoc`；部署脚本在 `agent-env/py` 建一个 Python 环境，装 openpyxl、python-docx、python-pptx、pypdf。agent 家的 AGENTS.md 写明了这些工具。

Codex 沙箱（只读也一样）依赖 bubblewrap 和非特权 user namespace。KVM 虚拟化的 VPS 一般可用，OpenVZ/LXC 类的可能不行；Ubuntu 23.10 以后默认用 AppArmor 限制这个功能，需要单独给 `/usr/bin/bwrap` 放行（见[部署手册](deploy.md)）。Codex 用的是系统的 bwrap，不是自带的。条件不满足时 Codex 启动会给出警告。

### 9.8 登录态运维

Codex 的 refresh token 只能用一次，每次续期都会轮换；多个进程共用同一份 `CODEX_HOME` 会互相作废（`refresh_token_reused`），严重时整条授权被吊销、需要手动重新登录。对策：

- 服务器单独做一次设备码登录（在设置页操作，见下文），不从其他机器复制 `auth.json`。
- `CODEX_HOME` 只给 runner 用，runner 只保持一个 app-server。M5 的常驻 `pd-codex` 已撤掉，它和 runner 自己的 app-server 不能同时运行；部署脚本发现 `pd-codex` 还在运行会直接退出（[部署手册](deploy.md)「停用 pd-codex」）。
- 不从备份恢复 `codex/`。
- runner 识别到鉴权错误时，把当前和排队中的运行标为 `waiting_auth`（不算失败），发 Bark；重新登录后自动继续。
- 设置页提供「重新登录 Codex」：app 通过数据库给 runner 下指令（runner 本来就在轮询），runner 通过 SDK 发起设备码登录（等同 `codex login --device-auth`），把验证链接和验证码写回数据库，页面上展示出来。`codex login` 一开始就会删除现有的 `auth.json`，所以这个按钮只在已掉线时可用。
- agent 不可用时，待办、云盘、提醒都不受影响。

### 9.9 适配层

runner 只通过 `codex_adapter.py` 使用 Codex：启动 app-server、新开 thread 跑一个 turn、事件流、鉴权检查和设备码登录。以后换成其他 agent，只替换这一层。

### 9.10 已撤掉：项目接力与定时 agent

M4、M5 让 agent 自己推进事情：

- **交给 Agent / 项目接力（M5）**：runner 把任务文件夹建成 Codex 项目，写 `HANDOFF.md` 先开工；你在 ChatGPT 桌面版里通过 SSH 打开这个远程项目接着做，做完 agent 用 MCP `deliver` 把文件交回云盘，在待办里验收、追问或收回。为此服务器上常驻一个共用的 app-server（`pd-codex`），runner 经 `codex_bridge` 连接。
- **定时 agent（M4）**：重复任务指派给 agent，到期时调度器自动排一次可写的运行。
- 配套的「指派给 agent」智能清单、Agent 看板（按 `agent_state` 分列）、可写沙箱和 agent 家的 git 快照、验收 diff。

现在都撤掉了：先只让 agent 读和出结论，事情由你自己做（§1）。代码、配置和服务一起删除，包括 `pd-codex.service`、`app.runner.daemon`、`app.runner.codex_bridge`、`codex_settings.py`、`PD_CODEX_DAEMON`、`PD_AGENT_EXECUTE_TIMEOUT`、运行 diff 接口和 MCP 的写工具。

迁移 `c3d8f0a6e5b1_read_only_agent`：

- 取消还在排队或运行的 `execute`、`followup`、`scheduled`；
- 任务负责人全部改回 `me`；从完善结果里删掉 `handoff`，从日历订阅的筛选里删掉 `assignee`；
- 删掉 `tasks.agent_state`、`tasks.codex_thread_id`、`agent_runs.commit_before`、`agent_runs.commit_after`（SQLite 原生 `DROP COLUMN`）。`tasks.assignee` 留着（§7）。

以后要捡回来：实现在提交 `d4dc515`（M5: hand tasks over to a Codex project and deliver results back）及其前后；当时的设计、实测结论（app-server 的 socket 走 WebSocket，需要桥接给 SDK 的 stdio；Codex 项目接口；桌面版的验证清单）和调研（ChatGPT 云端项目没有 API）在 `git show e84cdea:docs/ARCHITECTURE.md` 的 §9.10。

### 9.11 全库 Agent 与知识层（M6）

全库 Agent 不挂在某条任务上，面向整个库。第一批只做两件事：维护知识层（实体、主题、主题的来龙去脉），以及写周报（§8.8）。以后可以在同一套底座上加问答（「上个月港股精选那边我做了什么」）、整理建议（重复、拖了很久的任务）和规划。

**运行**

- `agent_runs.kind` 增加 `knowledge`（更新知识层）和 `report`（周报）。这两种运行不挂任务，`task_id` 改为可空。
- 队列、并发、`waiting_auth` 都沿用完善的机制；手动「刷新总览」跑完时用 Bark 推送「总览已更新」。
- 权限和完善一样（§9.7）：只读，可以联网。它不直接改任务，结果按 output schema 返回，由 runner 写数据库和文件。
- 工作区在 `agent/global/`：
  - `wiki/<主题>.md`：主题的来龙去脉。
  - `reports/`：周报。

**范围：清单的类别（`lists.knowledge_scope`）**

| 类别 | 知识层与图谱 | 个人回顾 | 工作周报 |
|---|---|---|---|
| 工作 `work` | 纳入 | 纳入 | 纳入 |
| 个人 `personal` | 纳入 | 纳入 | 不纳入 |
| 不纳入 `excluded` | 不读 | 不读 | 不读 |

- 新清单默认「工作」，收集箱默认「个人」。在清单设置里修改。
- 只有全库 Agent 受这个开关限制。回顾页的统计只在本地计算，照常显示；单条任务的完善是你主动发起的，也不受影响。
- 「不纳入」的清单内容不会发给 Codex，适合放健康、家庭这类私事。

**数据模型**

| 表 | 字段 |
|---|---|
| **entities** | `name`（唯一）、`kind`（`project` / `system` / `org` / `person` / `topic`）、`aliases`（JSON） |
| **task_entities** | `task_id`、`entity_id`、`source`（`llm` / `manual`） |
| **topics** | `name`、`description`、`summary`（Markdown，来龙去脉）、`status`（一句话现状）、`open_items`（JSON）、`archived_at?` |
| **topic_entities** | `topic_id`、`entity_id`：定义这个主题的实体 |
| **task_topics** | `task_id`、`topic_id`、`source`（`llm` / `manual`）、`rejected`（你手动移除的，不会再被加回）、`reason` |

另外 `tasks.knowledge_at` 记录这条任务上次处理的时间，比它更新过的任务要重新处理。

**流程**

1. **抽实体**：处理新增和改过的任务，每批约 150 条。提示词带上已有的实体名，让它尽量复用同样的写法。任务描述只取前 300 字。
2. **合并与主题**：合并同义实体，增删主题。主题数按任务量换算（约每 30～60 条一个，3 到 40 个）。已有主题尽量保留原 id：同名的直接沿用，否则按定义实体的重合度（≥0.5）认领，避免图谱每次刷新都变样。
3. **归属，分两步**：
   - 先召回候选：和主题共享「定义实体」的任务。出现在太多任务里的高频实体（比如 QDII、4.5系统）不单独用来召回。
   - 再核验：LLM 按主题逐批判断每个候选留下还是剔除，并写明理由。
4. **主题摘要**：有新成员的主题，重写来龙去脉，写进 `topics` 和 `wiki/`。
5. **触发时机**：
   - 第 1、3 步每晚自动处理当天新增和改过的任务。量小，开销也小。
   - 第 2、4 步在你点「刷新总览」或生成周报时执行。
   - 第一次全量回填也在「刷新总览」里触发，页面上显示进度。

**MCP 只读工具**：`review(start, end)`、`list_topics`、`get_topic(id)`；`search_tasks` 扩展按状态、完成时间、清单筛选。

**给完善带上下文**：完善时，提示词里附上这条任务所属主题的摘要，以及同主题最近的 10 条任务。

**验证结果（2026-09，嘀嗒导入的 1250 条任务）**

- **实体**：85% 的任务抽到了实体，714 个原始实体名合并成 349 个。
- **主题**：归纳出 40 个，与实际工作线吻合；来龙去脉写得有条理，还会说明数据的局限。
- **归属方式**：
  - 只按共享实体归入：准确率约 57%；
  - 让 LLM 直接逐条归类：准确率接近 100%，但只保留了约一半的相关任务；
  - 所以采用上面「召回加核验」两步。
- **成本**：全量处理一次约 37 次 Codex 调用、96 万 token，用时约 45 分钟。

### 9.12 聊天（M7）

网页上的聊天框：随口查东西、问待办、安排日程。网络受限时也能用：浏览器只连 dashboard，请求由 VPS 转给 OpenAI，不需要能打开 chatgpt.com，也不用装客户端。

- **入口**：侧栏「聊天」，路由 `/chat`、`/chat/:id`。宽屏左边会话列表、右边对话；手机上单栏。任务详情菜单里「聊聊这条」：新开一个会话，第一条消息带上这条任务的内容。
- **会话 ↔ Codex thread**：第一条消息新开 thread，之后每条消息恢复同一个 thread，上下文连续。thread 恢复失败时新开一个，并把这个会话最近几轮的问答附在消息前面。
- **每条消息一次 `chat` 运行**：沿用运行队列、取消、`waiting_auth` 和 SSE。同一个会话同时只能有一条在跑。聊天有自己的并发名额（`PD_CHAT_CONCURRENCY`，默认 2），不和完善、总览抢：全量刷新总览要跑 45 分钟。
- **权限**：沙箱只读、可联网（网页搜索、命令联网）；云盘直接读文件；待办通过 MCP 读写（§9.6），不能删除。写操作不逐条确认：你在对话里说了，它就做；这一轮建了、改了哪些任务，列在回复下面，点开就是那条任务。
- **提示词**：developer instructions 说明身份、时区和怎么用 todo 工具（日期按你的时区换算；建任务前先查有没有重复；拿不准的先问）。每条消息前加上当前时间。回复是普通 Markdown，不套 schema。
- **流式输出**：聊天运行把 `item/agentMessage/delta` 也写进事件文件，前端边收边显示；工具调用（查任务、建任务、网页搜索）显示成一行状态。
- **结果**：`{"text": "回复全文", "actions": [{"tool": "create_task", "task_id": "…", "title": "…", "error": null}]}`，`actions` 由 runner 从这一轮的写工具调用里整理。
- 不发 Bark；不计入回顾里的 Agent 次数（回顾只算挂在任务上的运行）。
- 会话可以改名、删除；删除时连同它的运行一起删。

接口（`/api/v1`）：`GET /conversations`、`POST /conversations`（第一条消息，可带 `task_id`）、`GET /conversations/{id}`（会话和每一轮）、`POST /conversations/{id}/messages`、`PATCH /conversations/{id}`（改名）、`DELETE /conversations/{id}`。流式输出和取消沿用 `/agent/runs/{id}/events`、`/agent/runs/{id}/cancel`。

## 10. API 约定

- 对外接口：`/api/v1/*`，JSON；错误沿用 FastAPI 默认的 `{"detail": ...}`。
- MCP：`/mcp`，只在本机访问，聊天用到它的写工具（§9.6）。
- 日历订阅：`/ics/{token}.ics`，公开访问，不经过 Access（§8.5）。
- 电子工牌：`/api/v1/badge/*`，走 Access 的 service token（§8.10）。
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

- [x] 浏览、新建文件夹、重命名、移动、删除到回收站、按名称搜索
- [x] 分片上传、断点续传
- [x] 下载与预览（支持 Range）
- [x] 任务附件（agent 运行时拿到附件的绝对路径，已实测能直接读取）
- [x] 「Agent」根目录（只读）、收进云盘
- [x] restic 备份（脚本、systemd timer 和手册已就绪，尚未在 VPS 上实际运行）

### M3：Agent 分析筛选

- [x] 在 VPS 上确认 Codex 沙箱可用（Ubuntu 24.04：只读挡住写入；可写模式只能写 `agent/`，不联网）
- [x] runner 进程、Codex 适配层、`agent_runs` 队列
- [x] todo MCP server
- [x] triage 与建议卡片（M5 期间改为「完善」，§9.2）
- [x] 「指派给 agent」看板（按 `agent_state` 分列；已撤掉，§9.10）
- [x] 运行事件 SSE、运行记录查看器
- [x] 登录态运维：`waiting_auth`、Bark 告警、重新登录按钮（真实的设备码登录流程尚未实测）

### M4：Agent 执行 + 待办增强

- [x] execute / followup 运行、agent 家的 git 快照、验收 diff（已撤掉，§9.10）
- [x] 重复任务
- [x] 定时 agent（重复 + 指派给 agent；已撤掉，§9.10）
- [x] 快速添加的智能识别
- [x] 日历视图
- [x] ICS 日历订阅（尚未在真实的日历应用里订阅验证）

### M5：两层 Agent（已撤销，§9.10）

项目接力已撤掉：先不让 agent 自己推进事情。留下来的只有前三项。

- [x] 单条任务的 Agent 改为「完善」：空字段直接填，已设过的给建议，可撤销；去掉单条任务上的执行入口（§9.2）
- [x] 待办 Agent 联网（每个 turn 用 `sandboxPolicy` 打开 `networkAccess`）
- [x] 服务器预装文档工具，写进 agent 家的 AGENTS.md
- [x] 完善结果增加 `handoff`，前端显示接力入口（已撤掉）
- [x] MCP `deliver` 工具（已撤掉）
- [x] 接力：任务文件夹建成 Codex 项目，写 `HANDOFF.md`，runner 先开工（已撤掉）
- [x] 常驻的 app-server（`pd-codex`），runner 经桥接连接（已撤掉）
- 用桌面版完成接力的 3 项验证：不再需要

### M6：知识层与总览（§9.11、§8.9）

- [x] 全库 Agent 运行：`task_id` 可空，新增 `knowledge`、`report` 两种运行
- [x] 数据模型：entities、task_entities、topics、topic_entities、task_topics、reports、`lists.knowledge_scope`、`tasks.knowledge_at`
- [x] 知识层流程：抽实体、合并与主题、召回加核验、主题摘要（小规模数据已用真实 Codex 跑通；全量回填待你在正式环境里触发）
- [x] 总览页（最近的主线图谱和榜单）、主题页
- [x] 周报：个人回顾和工作周报，模板可在设置页编辑
- [x] MCP 只读工具；单任务 Agent 带上主题上下文
- 已知限制：任何修改都会刷新任务的 `updated_at`，包括拖动排序这类与内容无关的改动。这样的任务在当晚也会被重新抽取一次，多花一点额度，但结果不受影响。

### 电子工牌（§8.10）

- [x] `badge/snapshot`、`badge/ops` 接口，`badge_ops` 表与 settings 的工牌字段
- [ ] 设置页填写名片和状态（目前只能用 `PATCH /api/v1/settings` 改）
- [ ] 在 Access 里配置 Service Auth，用真实工牌联调

### 只读 Agent（§9.10）

- [x] 撤掉项目接力、定时 agent、「指派给 agent」智能清单和看板；MCP 只保留只读工具
- [x] 每个 turn 都是只读沙箱加联网，每次新开 thread；去掉 git 快照、`pd-codex` 和桥接
- [x] 迁移 `c3d8f0a6e5b1`：取消进行中的执行类运行，负责人改回 `me`，删掉不再用的列
- [x] 前端去掉「交给 Agent…」、定时执行、Agent 看板、执行结果卡片和日历订阅的负责人筛选；`@agent` 一律是完善
- [x] 服务器上停用 `pd-codex`、替换 `data/agent/AGENTS.md`（部署手册「停用 pd-codex」）

### M7：聊天（§9.12）

- [x] MCP 写工具：`create_task`、`update_task`（含日期、状态）；完善和全库 Agent 的提示词禁止调用
- [x] `conversations` 表、`chat` 运行、恢复 thread、聊天的独立并发名额、流式事件
- [x] 聊天页面：会话列表、流式回复、工具状态、本轮改动的任务；任务详情「聊聊这条」
- [x] 服务器上用真实 Codex 验证：多轮上下文、网页搜索、建任务和改日期
- [x] 服务器上替换 `data/agent/AGENTS.md`（加了聊天的说明）

## 12. 后续加固（初版不做）

- **专用 `agent` 系统用户**：Codex 沙箱不限制读，要靠 Unix 权限挡住 `app.db`、含 Bark key 的配置文件、cloudflared 凭据。
- **app 校验 Access JWT**（`Cf-Access-Jwt-Assertion`）：cloudflared 和 agent 都从本机访问 app，只有 JWT 能区分两者。
- **`/mcp` 加 token**。它现在带写工具，靠「只在本机访问」保护；以后要给本地的 Codex、Claude Code 用，得先加鉴权（OAuth）。
- **按 thread 限制 MCP 写工具**：现在完善和全库 Agent 只靠提示词不去调用写工具。
- **runner 不直接访问数据库**：改为通过 app 的内部接口领任务、回传事件，配合专用用户使用。
- **systemd 加固选项**：`ProtectSystem`、`ProtectHome`、`ReadWritePaths` 等。
- **收紧联网范围**：agent 只读，但读得到云盘和任务，命令又能联网。用 Codex 的网络策略按域名放行，防止它被网页内容诱导，把这些内容发出去。

## 13. 待定

- **VPS 配置**（磁盘、内存）：决定云盘是否需要尽早切到 R2，以及 agent 并发数。
- **公开分享链接**：是否需要。需要的话要加 `share_links` 表和 Access Bypass 策略。
- **以后可能的方向**：习惯打卡、完整统计、智能清单的看板（按字段自动分列）、订阅外部日历（导入 ICS）。
- **让 agent 自己推进事情**：替你执行任务、定时执行、把产出交回来。M4、M5 做过一版（§9.10），真要再做，先想清楚权限（§12）和验收方式。
