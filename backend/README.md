# Backend

Python 3.12, FastAPI, synchronous SQLAlchemy 2, SQLite and APScheduler.

Run from this directory:

```sh
uv run alembic upgrade head
uv run fastapi dev app/main.py
```

Migrations must run before application startup. Startup creates the settings singleton and
inbox. Use **one uvicorn worker**, since the reminder scheduler runs in the application process.

Configuration uses the `PD_` environment prefix:

| Variable | Default |
| --- | --- |
| `PD_DATA_DIR` | `<repo>/data` |
| `PD_DATABASE_URL` | SQLite `app.db` under the data directory |
| `PD_SCHEDULER_ENABLED` | `true` |
| `PD_PUBLIC_BASE_URL` | Unset; enables Bark task deep links when configured |
| `PD_FRONTEND_DIST` | `<repo>/frontend/dist` |

API: `/api/v1`; schema: `/openapi.json`; interactive documentation: `/docs`.
A frontend build is served when its directory exists, including SPA history fallback.

Tasks default to all-day with no dates. Timed input must include a UTC offset; output is UTC.
Switching date kinds clears the other kind's fields. Subtasks inherit the parent's list
and cannot have sections. Move requests keep omitted placement fields; send explicit null
to clear a section or parent. Cross-list moves from a section must specify a section valid
in the target list or null.

Relative reminders use the start field first, then the due field; all-day anchors are 09:00
in the settings timezone. Per the M1 contract, reminders (including absolute reminders)
remain inactive without a task anchor. Sent reminders stay sent; replacing the reminders
creates new entries. Failed Bark requests remain pending for the next tick.

Verification:

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Tests use isolated SQLite databases and disable the application scheduler. Scheduler behavior
is tested directly with mocked HTTP, including failure/retry and sent-state persistence.

## Agent runner

Behaviour and design live in [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) §9; this section
covers running it. After migrating and starting the app, run the worker in a second terminal
with the same `PD_DATA_DIR` / `PD_DATABASE_URL`:

```sh
uv run python -m app.runner
```

Run one runner process. The installed `openai-codex` package supplies the Codex binary; a
separate CLI is unnecessary. The runner starts its own Codex app-server through the SDK, using
`PD_CODEX_HOME` (locally your normal Codex login). Never run a second app-server on the same
Codex home: refresh tokens are single-use, so two processes revoke each other's login (§9.8).
Tests inject a fake adapter and never touch Codex or your account.

| Variable | Default |
| --- | --- |
| `PD_CODEX_HOME` | Unset; uses the SDK's normal Codex home |
| `PD_AGENT_CONCURRENCY` | `1`; refine and library runs |
| `PD_CHAT_CONCURRENCY` | `2`; chat runs have their own slots |
| `PD_APP_URL` | `http://127.0.0.1:8000`; Codex reaches the todo MCP at `/mcp/` here |
| `PD_AGENT_TURN_TIMEOUT` | `900` seconds per turn |

Every turn uses a read-only sandbox with network access and live web search. Background runs
open a new thread each time and answer to an output schema; the runner, not the agent, writes
their results: refine results are applied to the task (empty fields filled, subtasks and an
"—— Agent 补充" block appended, the rest kept as suggestions, all undoable). Chat runs (§9.12)
continue their conversation's thread, reply in plain Markdown that streams to the page, and
change tasks themselves through the todo MCP's write tools.

The runner `git init`s `data_dir/agent` (so Codex applies its root `AGENTS.md`), copies missing
files from `deploy/agent-home`, uses `agent/tasks/<task-id>/` as each task's working directory,
`agent/chat/` for chat and `agent/global/` for library-wide runs (the runner writes `wiki/` and `reports/`). It takes
no snapshots. JSONL events are appended to `data_dir/runs/<run-id>.jsonl`.

Run kinds: `refine`, the library-wide `knowledge` and `report`, and `chat`. Older kinds (`triage`,
`execute`, `followup`, `scheduled`, `deliver`) remain in history only. Endpoints, all under
`/api/v1` with full schemas in `/openapi.json`:

| Method / path | Purpose |
| --- | --- |
| `POST /tasks/{id}/agent/refine` | Queue a refine run; a duplicate active run returns 409 |
| `GET /agent/runs?task_id=&limit=20` | Newest-first `AgentRunOut[]` |
| `GET /agent/runs/{id}` | `AgentRunOut` |
| `POST /agent/runs/{id}/cancel` | Queued/waiting runs cancel immediately, running runs request interrupt |
| `GET /agent/runs/{id}/events` | SSE: JSONL `data`, 15-second `: ping`, terminal `event: end` |
| `GET /agent/status` | Heartbeat/online, auth/account, login details, queued/running counts |
| `POST /agent/login` | Requests device login; 409 if authenticated or login already pending |
| `POST /knowledge/refresh`, `POST /reports` | Queue library-wide runs (§9.11) |
| `GET/POST /conversations`, `GET/PATCH/DELETE /conversations/{id}` | Chat conversations; creating one queues its first message (§9.12) |
| `POST /conversations/{id}/messages` | Queue the next message; 409 while the previous one is answered |

The unauthenticated `/mcp/` endpoint (reachable only on the server) reads with `search_tasks`,
`get_task`, `review`, `list_topics`, `get_topic`, and writes with `create_task` and
`update_task` (dates, status, tags; no deletes). Every thread sees the write tools; refine and
library prompts forbid them, chat uses them. Lists excluded from the agent stay invisible.

On auth loss, the runner pauses queued work as `waiting_auth`, alerts through Bark once per
outage, and requeues it after successful authentication. The only other push is "总览已更新"
after a manual knowledge refresh; refine never pushes. Device login stays in a background
coroutine so heartbeats and running turns continue.

Implementation details: SQLite partial unique indexes enforce one active run per task and per
conversation (and one active `knowledge` / `report` run), and claims use conditional updates. Prompt wording in
`app/runner/prompts.py` is product text; Ruff's line-length check is disabled only there.
