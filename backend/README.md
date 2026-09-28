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
