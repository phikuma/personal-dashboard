import asyncio
import json
from datetime import UTC, datetime

from sqlalchemy import select

from app.models import AgentRun, Task, TaskCompletion
from app.runner.codex_adapter import TurnOutcome
from app.runner.main import Runner
from app.services.agent import enqueue_scheduled
from tests.test_runner import FakeAdapter

EXECUTION = {
    "summary": "简报已生成",
    "outcome": "done",
    "report": "# 简报",
    "files": [],
    "questions": [],
    "next_steps": [],
}
NOW = datetime(2026, 9, 28, 2, 0, tzinfo=UTC)  # 10:00 in Asia/Shanghai


def scheduled_runs(factory):
    with factory() as db:
        return list(db.scalars(select(AgentRun).where(AgentRun.kind == "scheduled")))


def test_enqueue_due_occurrences_once(api, factory):
    api.patch("/settings", timezone="Asia/Shanghai")
    daily = api.task("每日简报", assignee="agent", due_date="2026-09-28", repeat_rule="FREQ=DAILY")
    timed = api.task(
        "周报",
        assignee="agent",
        is_all_day=False,
        due_at="2026-09-28T01:00:00Z",
        repeat_rule="FREQ=WEEKLY",
    )
    api.task("以后", assignee="agent", due_date="2026-09-29", repeat_rule="FREQ=DAILY")
    api.task("不重复", assignee="agent", due_date="2026-09-28")
    api.task("自己做", due_date="2026-09-28", repeat_rule="FREQ=DAILY")

    with factory() as db:
        assert sorted(enqueue_scheduled(db, NOW)) == sorted([daily["id"], timed["id"]])
    runs = {run.task_id: run for run in scheduled_runs(factory)}
    assert runs[daily["id"]].occurrence == "2026-09-28"
    assert runs[timed["id"]].occurrence == "2026-09-28T01:00:00+00:00"
    assert api.get(f"/tasks/{daily['id']}")["agent_state"] == "executing"

    # Same occurrence again: nothing new, even after the first run has finished.
    with factory() as db:
        for run in db.scalars(select(AgentRun)):
            run.status = "succeeded"
        db.commit()
        assert enqueue_scheduled(db, NOW) == []
    assert len(scheduled_runs(factory)) == 2


def test_all_day_waits_for_nine_local(api, factory):
    api.patch("/settings", timezone="Asia/Shanghai")
    api.task("早报", assignee="agent", due_date="2026-09-28", repeat_rule="FREQ=DAILY")
    with factory() as db:
        assert enqueue_scheduled(db, datetime(2026, 9, 28, 0, 59, tzinfo=UTC)) == []
        assert len(enqueue_scheduled(db, datetime(2026, 9, 28, 1, 0, tzinfo=UTC))) == 1


def test_cancel_queued_scheduled_run_clears_state(api, factory):
    task = api.task("早报", assignee="agent", due_date="2026-09-01", repeat_rule="FREQ=DAILY")
    with factory() as db:
        enqueue_scheduled(db)
    run = scheduled_runs(factory)[0]
    assert api.post(f"/agent/runs/{run.id}/cancel")["status"] == "cancelled"
    assert api.get(f"/tasks/{task['id']}")["agent_state"] is None


def run_scheduled(factory, config, outcome):
    async def scenario():
        runner = Runner(factory, config, FakeAdapter(outcome))
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())


def test_runner_advances_series_after_run(api, factory, config):
    task = api.task("早报", assignee="agent", due_date="2026-09-01", repeat_rule="FREQ=DAILY")
    with factory() as db:
        enqueue_scheduled(db)
    run_scheduled(factory, config, TurnOutcome("thread-1", "completed", json.dumps(EXECUTION)))
    current = api.get(f"/tasks/{task['id']}")
    assert current["status"] == "open" and current["agent_state"] is None
    assert current["due_date"] > "2026-09-01"
    with factory() as db:
        assert db.scalar(select(TaskCompletion.occurrence)).isoformat() == "2026-09-01"


def test_failed_run_still_advances(api, factory, config):
    task = api.task("早报", assignee="agent", due_date="2026-09-01", repeat_rule="FREQ=DAILY")
    with factory() as db:
        enqueue_scheduled(db)
    run_scheduled(factory, config, TurnOutcome("thread-1", "failed", error="炸了"))
    assert scheduled_runs(factory)[0].status == "failed"
    assert api.get(f"/tasks/{task['id']}")["due_date"] > "2026-09-01"


def test_last_occurrence_completes_task(api, factory, config):
    task = api.task(
        "最后一次", assignee="agent", due_date="2026-09-01", repeat_rule="FREQ=DAILY;COUNT=1"
    )
    with factory() as db:
        enqueue_scheduled(db)
    run_scheduled(factory, config, TurnOutcome("thread-1", "completed", json.dumps(EXECUTION)))
    with factory() as db:
        assert db.get(Task, task["id"]).status == "done"
