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
separate CLI is unnecessary. Locally the runner starts its own Codex app-server with your normal
Codex login. In production `pd-codex.service` (`python -m app.runner.daemon`) keeps one shared
app-server, and the runner reaches it through `app.runner.codex_bridge` (§9.10). Tests inject a
fake adapter and never touch Codex or your account.

| Variable | Default |
| --- | --- |
| `PD_CODEX_HOME` | Unset; uses the SDK's normal Codex home |
| `PD_CODEX_DAEMON` | `false`; `true` connects to the shared app-server instead of starting one |
| `PD_AGENT_CONCURRENCY` | `1` |
| `PD_APP_URL` | `http://127.0.0.1:8000`; Codex reaches the todo MCP at `/mcp/` here |
| `PD_AGENT_TURN_TIMEOUT` | `900` seconds (refine, knowledge, report) |
| `PD_AGENT_EXECUTE_TIMEOUT` | `3600` seconds (execute, followup, scheduled) |

The runner initializes `data_dir/agent` as a git repository, copies missing files from
`deploy/agent-home`, uses `agent/tasks/<task-id>/` as each task's working directory and
`agent/global/` for library-wide runs. Writable runs are snapshotted before and after; JSONL
events are appended to `data_dir/runs/<run-id>.jsonl`.

Run kinds: `refine`, `execute` (hand-over), `followup`, `scheduled`, `deliver` (recorded when the
client delivers, never run), and the library-wide `knowledge` and `report`. Endpoints, all under
`/api/v1` with full schemas in `/openapi.json`:

| Method / path | Purpose |
| --- | --- |
| `POST /tasks/{id}/agent/refine` | Queue a refine run; a duplicate active run returns 409 |
| `POST /tasks/{id}/agent/execute` | Hand the task over (optional `message`) |
| `POST /tasks/{id}/agent/followup` | Follow up on the task's thread (`message` required) |
| `GET /agent/runs?task_id=&limit=20` | Newest-first `AgentRunOut[]` |
| `GET /agent/runs/{id}` | `AgentRunOut` |
| `GET /agent/runs/{id}/diff` | Files and patch between the run's snapshots |
| `POST /agent/runs/{id}/cancel` | Queued/waiting runs cancel immediately, running runs request interrupt |
| `GET /agent/runs/{id}/events` | SSE: JSONL `data`, 15-second `: ping`, terminal `event: end` |
| `GET /agent/status` | Heartbeat/online, auth/account, login details, queued/running counts |
| `POST /agent/login` | Requests device login; 409 if authenticated or login already pending |
| `POST /knowledge/refresh`, `POST /reports` | Queue library-wide runs (§9.11) |

The unauthenticated `/mcp/` endpoint exposes `search_tasks`, `get_task`, `create_task`,
`update_task`, `deliver`, and the read-only `review`, `list_topics`, `get_topic`. Writes reuse
the task services; the agent cannot complete or delete tasks.

On auth loss, the runner pauses queued work as `waiting_auth`, alerts through Bark once per
outage, and requeues it after successful authentication. Device login stays in a background
coroutine so heartbeats and running turns continue.

Implementation details: SQLite partial unique indexes enforce one active run per task (and one
active `knowledge` / `report` run), and claims use conditional updates. Prompt wording in
`app/runner/prompts.py` is product text; Ruff's line-length check is disabled only there.
