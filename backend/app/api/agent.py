import asyncio
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import DB
from app.models import AgentRun
from app.runner.workspace import run_diff
from app.schemas.agent import AgentExecuteIn, AgentFollowupIn, AgentRunOut, AgentStatus, RunDiff
from app.services import agent as service
from app.services.tasks import get

router = APIRouter(tags=["agent"])


@router.post("/tasks/{id}/agent/refine", response_model=AgentRunOut)
def refine_task(id: str, db: DB):
    return service.enqueue(db, id)


@router.post("/tasks/{id}/agent/execute", response_model=AgentRunOut)
def execute_task(id: str, body: AgentExecuteIn, db: DB):
    return service.enqueue(db, id, "execute", body.message)


@router.post("/tasks/{id}/agent/followup", response_model=AgentRunOut)
def followup_task(id: str, body: AgentFollowupIn, db: DB):
    return service.enqueue(db, id, "followup", body.message)


@router.get("/agent/runs/{id}/diff", response_model=RunDiff)
def get_agent_diff(id: str, db: DB, request: Request):
    run = get(db, AgentRun, id)
    if not run.commit_before or not run.commit_after:
        raise HTTPException(409, "运行快照尚不完整，无法查看差异")
    return run_diff(
        request.app.state.config.data_dir / "agent", run.commit_before, run.commit_after
    )


@router.get("/agent/runs", response_model=list[AgentRunOut])
def get_agent_runs(db: DB, task_id: str | None = None, limit: int = Query(20, ge=1, le=200)):
    query = select(AgentRun)
    if task_id is not None:
        query = query.where(AgentRun.task_id == task_id)
    return [
        service.serialize(db, run)
        for run in db.scalars(
            query.order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(limit)
        )
    ]


@router.get("/agent/runs/{id}", response_model=AgentRunOut)
def get_agent_run(id: str, db: DB):
    return service.serialize(db, get(db, AgentRun, id))


@router.post("/agent/runs/{id}/cancel", response_model=AgentRunOut)
def cancel_agent_run(id: str, db: DB):
    return service.cancel(db, id)


@router.get("/agent/status", response_model=AgentStatus)
def get_agent_status(db: DB):
    return service.status(db)


@router.post("/agent/login", response_model=AgentStatus)
def login_agent(db: DB):
    return service.request_login(db)


@router.get(
    "/agent/runs/{id}/events",
    response_model=None,
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def get_agent_events(id: str, db: DB, request: Request):
    run = get(db, AgentRun, id)
    path = request.app.state.config.data_dir / "runs" / f"{run.id}.jsonl"
    factory = request.app.state.session_factory

    def read(offset):
        # Check terminal state before reading: the writer flushes before committing it.
        with factory() as session:
            row = session.get(AgentRun, id)
            final = row is None or row.status in service.FINAL
        lines = []
        if path.exists():
            with path.open("rb") as file:
                file.seek(offset)
                while line := file.readline():
                    if not final and not line.endswith(b"\n"):
                        break
                    lines.append(line.decode("utf-8").rstrip("\r\n"))
                    offset = file.tell()
        return offset, lines, final

    async def events():
        offset, ping = 0, time.monotonic()
        while True:
            offset, lines, final = await asyncio.to_thread(read, offset)
            for line in lines:
                yield f"data: {line}\n\n"
            if final:
                yield "event: end\ndata: {}\n\n"
                return
            if time.monotonic() - ping >= 15:
                yield ": ping\n\n"
                ping = time.monotonic()
            await asyncio.sleep(0.5)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
