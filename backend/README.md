# Task core backend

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

## Agent triage (M3)

After migrating and starting the app, run the worker in a second terminal with the same
`PD_DATA_DIR` / `PD_DATABASE_URL`:

```sh
uv run python -m app.runner
```

Run one runner process. It owns one persistent Codex app-server, with configurable concurrent
threads. The installed `openai-codex` package supplies the binary; a separate CLI is unnecessary.
Tests inject a fake adapter and do not access Codex or your account.

| Variable | Default |
| --- | --- |
| `PD_CODEX_HOME` | Unset; uses the SDK's normal Codex home |
| `PD_AGENT_CONCURRENCY` | `1` |
| `PD_APP_URL` | `http://127.0.0.1:8000`; runner connects to `/mcp/` here |
| `PD_AGENT_TURN_TIMEOUT` | `900` seconds |

The runner initializes `data_dir/agent` as a git repository, copies missing files from
`deploy/agent-home`, and uses `agent/tasks/<task-id>/` as each task's working directory.
Triage uses a read-only sandbox and the existing product prompt. Git snapshots and execution
remain M4 work. JSONL events are appended to `data_dir/runs/<run-id>.jsonl`.

All JSON endpoints below are under `/api/v1`, with their full schemas in `/openapi.json`:

| Method / path | Response |
| --- | --- |
| `POST /tasks/{id}/agent/triage` | `AgentRunOut`; queues triage, duplicate active run returns 409 |
| `GET /agent/runs?task_id=&limit=20` | Newest-first `AgentRunOut[]` |
| `GET /agent/runs/{id}` | `AgentRunOut` |
| `POST /agent/runs/{id}/cancel` | `AgentRunOut`; queued/waiting runs cancel immediately, running runs request interrupt |
| `GET /agent/runs/{id}/events` | SSE: JSONL `data`, 15-second `: ping`, terminal `event: end` |
| `GET /agent/status` | Heartbeat/online, auth/account, login details, queued/running counts |
| `POST /agent/login` | Same status shape; requests device login, returns 409 if authenticated or login already pending |

`AgentRunOut` includes all run columns, `task_title`, and nullable typed `TriageResult`:
summary, verdict, duplicates (`task_id`, title, reason), priority, suggested_due, tags,
subtasks, agent_can_do, questions, notes. Task views accept `view=agent`; view counts add
`agent` for open, non-deleted tasks awaiting a decision.

The unauthenticated `/mcp/` endpoint exposes `search_tasks`, `get_task`, `create_task`, and
`update_task`. Writes reuse the task services; update cannot complete or delete tasks.
On auth loss, the runner pauses queued work, alerts through Bark once per outage, and
requeues waiting work after successful authentication. Device login stays in a background
coroutine so heartbeats and running turns continue. Login URLs/codes are cleared when it ends.

Implementation details: a SQLite partial unique index enforces one active run per task,
and claims use conditional updates. The prompt text is unchanged; Ruff's line-length check
is disabled only for `app/runner/prompts.py` to preserve its wording.
