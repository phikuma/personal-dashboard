# CLAUDE.md

自用的「带事项管理的 Codex」：嘀嗒清单式待办 + 云盘 + Codex 驱动的 agent，单用户，部署在一台 VPS 上（Cloudflare Tunnel + Access，systemd，不用 Docker）。

**设计以 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 为准**（中文，按 § 编号引用，代码注释和提交信息里也用 `§9.10` 这种写法）。实现和文档有偏离时，先改文档再改代码。上线和运维见 [docs/deploy.md](docs/deploy.md)。

## 常用命令

后端（`backend/`，Python 3.12 + uv）：

```sh
uv run alembic upgrade head            # 启动前必须先迁移
uv run fastapi dev app/main.py         # :8000，接口文档 /docs
uv run python -m app.runner            # agent runner（可选，第二个终端）
uv run pytest                          # 单个：uv run pytest tests/test_tasks.py -k name
uv run ruff check . && uv run ruff format --check .
```

前端（`frontend/`，Vite + React 19 + shadcn/ui + Tailwind v4）：

```sh
npm run dev                            # :5173，/api 代理到 :8000
npm run gen:api                        # 后端接口改动后必须运行，并提交生成的 openapi.json / schema.d.ts
npm run lint                           # oxlint
npm run build                          # tsc -b + vite build；前端没有单测，靠它做类型检查
```

## 结构与约定

**两个进程，同一份代码和 SQLite（WAL）**：
- `app`（`app/main.py`）：FastAPI，`/api/v1/*`、`/mcp`（给 agent 的 todo 工具，只在本机访问）、`/ics/{token}.ics`、托管前端构建产物。APScheduler 在进程内，所以**只能单个 uvicorn worker**。
- `runner`（`app/runner/`，`python -m app.runner`）：从 `agent_runs` 领任务、驱动 Codex、回写结果。它通过 SDK 自己启动唯一的 Codex app-server（`PD_CODEX_HOME`），没有常驻的 `pd-codex`。

**后端分层**：`api/`（薄路由，`DB` 依赖来自 `api/deps.py`）→ `services/`（业务逻辑，MCP 和 API 共用）→ `models/`（SQLAlchemy 2，同步）；`schemas/` 是 Pydantic 入参出参。
- OpenAPI 的 operationId 就是路由函数名（`generate_unique_id_function=lambda route: route.name`），**路由函数名全局唯一**，改名会改变前端生成的类型。
- 配置走 `app/core/config.py`，环境变量前缀 `PD_`。数据默认在仓库根的 `data/`（git 忽略）。
- 主键 UUIDv7 字符串；时间存 UTC；用户数据软删除（`deleted_at`）。
- 排序用 fractional indexing 的 `sort_key`，只在所属容器内比较，统一走 `services/ordering.py`。
- **时间字段**：全天任务用 `start_date`/`due_date`，定时任务用 `start_at`/`due_at` + `timezone`，两组互斥，不要用「当天 00:00」表示全天（§7）。
- 迁移在 `alembic/versions/`，新迁移接在当前 head 之后；涉及数据搬迁的迁移配一个 `tests/test_*_migration.py`。

**Agent / Codex**：
- agent 的三种用法：完善单条任务（`refine`）、全库的知识层和周报（`knowledge` / `report`）、网页聊天（`chat`，§9.12）。每个 turn 都是只读沙箱加联网；后台运行每次新开 thread，聊天恢复会话的 thread，并且有自己的并发名额。不再有交给 Agent、定时 agent、git 快照（M5 已撤掉，§9.10）。
- 只通过 `app/runner/codex_adapter.py` 使用 Codex，app-server 的环境变量和 `-c` 配置（`codex_env`、`codex_overrides`）也在这里。它调用了 SDK 内部的 `_start_turn`，`openai-codex` 版本靠 `uv.lock` 锁定，升级时要跑 `test_codex_adapter.py`。
- `app/runner/prompts.py` 里提示词和 output schema 的措辞是产品内容，不要顺手改写（ruff 的 E501 只在这个文件关闭）。
- MCP（§9.6）：读工具大家都用；写工具 `create_task`、`update_task` 只给聊天用，但所有 thread 都看得到，完善和全库 Agent 靠提示词不去调用。agent 不写文件；完善结果由 runner 写回任务，全库 Agent 的结果由 runner 写数据库和 `agent/global/`。
- 测试注入假 adapter，**不要在测试里访问真实 Codex**；也不要复制或共用 `auth.json` / `CODEX_HOME`（refresh token 会互相作废，§9.8）。
- `deploy/agent-home/AGENTS.md` 是服务器上 agent 的长期指令，不是给本仓库开发用的。runner 只补缺少的文件，改了它要手动替换服务器上的 `data/agent/AGENTS.md`。

**测试**：`tests/conftest.py` 用 `tmp_path` 建独立 SQLite（`Base.metadata.create_all`，不走迁移），关闭调度器；用 `api` fixture 发请求（`api.post("/tasks", ...)`，自动断言状态码）。调度相关逻辑直接调用函数测，HTTP 用 mock。

**前端**：
- 按领域放在 `src/features/<domain>/`，每个领域的 `api.ts` 封装 TanStack Query hooks：`unwrap(api.GET("/api/v1/...", ...))`，类型从 `@/lib/api/types` 取。改任务的 mutation 之后用 `invalidateTaskData` 刷新相关查询。
- 路由在 `src/router.tsx`，页面在 `src/pages/`；`src/components/ui/` 是 shadcn 生成的组件。路径别名 `@` → `src/`。
- 界面文案用中文；代码、注释、提交信息用英文。

## 其他

- 提交信息：英文，首行是一句结果描述（不用 `feat:` 之类的前缀），正文解释为什么这样做。
- 根目录的 `*.pem`、`Dida-backup-*.csv` 是私人文件（已 git 忽略），不要读取内容、不要提交。
- `.worktrees/` 用来放并行开发的 git worktree。
- 电子工牌（§8.10）的固件和同步协议不在这个仓库里。
