import asyncio
import json
from datetime import UTC, date, datetime

import pytest
from openai_codex import Sandbox
from sqlalchemy import select

from app.models import AgentRun, Report, Task, Topic
from app.runner import prompts as p
from app.runner.codex_adapter import TurnOutcome
from app.runner.library import report_prompt
from app.runner.main import Runner
from app.services import agent
from app.services import knowledge as k
from tests.test_knowledge import topic
from tests.test_runner import FakeAdapter


class LibraryAdapter(FakeAdapter):
    def __init__(self, factory, run_id, interrupt_stage=None):
        super().__init__()
        self.factory, self.run_id, self.interrupt_stage = factory, run_id, interrupt_stage
        self.stages = []
        self.concurrency = self.peak = 0

    async def run_turn(self, **kwargs):
        self.calls.append(kwargs)
        self.concurrency += 1
        self.peak = max(self.peak, self.concurrency)
        await asyncio.sleep(0.001)
        self.concurrency -= 1
        with self.factory() as db:
            run = db.get(AgentRun, self.run_id)
            stage = run.progress["stage"] if run.progress else "report"
        self.stages.append(stage)
        if self.interrupt_stage == stage:
            self.interrupt_stage = None
            return TurnOutcome(None, "unauthorized", error="重新登录")
        schema = kwargs["schema"]
        if schema == p.EXTRACT_SCHEMA:
            rows = [
                json.loads(line) for line in kwargs["prompt"].splitlines() if line.startswith("{")
            ]
            result = {
                "tasks": [
                    {"id": t["id"], "entities": [{"name": "项目", "kind": "project"}]} for t in rows
                ]
            }
        elif schema == p.MERGE_SCHEMA:
            result = {
                "entities": [{"name": "项目", "kind": "project", "aliases": []}],
                "topics": [{"name": "项目进展", "description": "上线工作", "entities": ["项目"]}],
            }
        elif schema == p.VERIFY_SCHEMA:
            rows = [
                json.loads(line) for line in kwargs["prompt"].splitlines() if line.startswith("{")
            ]
            result = {"tasks": [{"id": t["id"], "keep": True, "reason": "具体步骤"} for t in rows]}
        elif schema == p.STORY_SCHEMA:
            result = {
                "summary": "已经启动，正在推进。",
                "timeline": [{"date": "2026-09-28", "event": "启动"}],
                "status": "进行中",
                "open_items": ["上线"],
                "unrelated": [],
            }
        else:
            result = {"summary": "周报已生成", "markdown": "# 本周工作\n\n项目取得进展。"}
        kwargs["on_event"]({"method": "turn/completed", "payload": {}})
        return TurnOutcome("global-thread", "completed", json.dumps(result))


def test_knowledge_end_to_end_progress_auth_and_incremental(api, factory, config, monkeypatch):
    hidden = api.post("/lists", name="隐私", knowledge_scope="excluded")
    api.task("秘密哨兵", content="不应发送", list_id=hidden["id"])
    task = api.task("启动项目")
    api.task("项目排期")  # a line of work needs two tasks to stay on the overview
    run = api.post("/knowledge/refresh")
    adapter = LibraryAdapter(factory, run["id"], "assign")
    notices = []

    async def scenario():
        runner = Runner(factory, config, adapter)

        async def notify(*args):
            notices.append(args)

        runner.notify = notify
        await runner.start()
        await runner.execute(runner.claim())
        assert api.get(f"/agent/runs/{run['id']}")["status"] == "waiting_auth"
        await runner.set_auth("ok")
        await runner.execute(runner.claim())
        saved = api.get(f"/agent/runs/{run['id']}")
        assert saved["status"] == "succeeded"
        assert saved["progress"] == {"stage": "summarize", "done": 1, "total": 1}
        assert saved["result"]["topics"] == 1
        assert saved["result"]["tasks_processed"] == 2
        assert saved["commit_before"] is saved["commit_after"] is None
        assert adapter.stages == ["extract", "merge", "assign", "assign", "summarize"]
        with factory() as db:
            assert k.pending(db) == []
            assert "时间线" in db.scalar(select(Topic)).summary
            assert db.get(Task, task["id"]).codex_thread_id is None
        new = api.task("第二步")
        with factory() as db:
            incremental = agent.enqueue_library(db, "knowledge", "incremental")
        adapter.run_id = incremental.id
        adapter.stages.clear()
        await runner.execute(runner.claim())
        assert adapter.stages == ["extract", "assign"]
        assert api.get(f"/tasks/{new['id']}/topics")
        assert len([n for n in notices if n[0] == "总览已更新"]) == 1
        await runner.close()

    asyncio.run(scenario())
    assert all(c["sandbox"] == Sandbox.read_only for c in adapter.calls)
    assert all(c["cwd"] == config.data_dir / "agent/global" for c in adapter.calls)
    assert all(
        "秘密哨兵" not in c["prompt"] and "不应发送" not in c["prompt"] for c in adapter.calls
    )
    assert len(list((config.data_dir / "agent/global/wiki").glob("*.md"))) == 1
    events = [
        json.loads(line)
        for line in (config.data_dir / f"runs/{run['id']}.jsonl").read_text().splitlines()
    ]
    assert {e["payload"]["stage"] for e in events if e["method"] == "runner/progress"} == {
        "extract",
        "merge",
        "assign",
        "summarize",
    }


@pytest.mark.parametrize("stage", ["extract", "merge", "assign", "summarize"])
def test_cancel_between_turns(api, factory, config, stage):
    api.task("项目")
    run = api.post("/knowledge/refresh")
    adapter = LibraryAdapter(factory, run["id"])
    original = adapter.run_turn

    async def cancel(**kwargs):
        result = await original(**kwargs)
        if adapter.stages[-1] == stage:
            with factory() as db:
                agent.cancel(db, run["id"])
        return result

    adapter.run_turn = cancel

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "cancelled"
    assert adapter.stages[-1] == stage
    assert saved["commit_before"] is None


def test_parallel_limit_and_task_changes_during_turn(api, factory, config):
    seed = api.task("种子")
    with factory() as db:
        for i in range(451):
            db.add(Task(title=f"任务{i}", list_id=seed["list_id"], sort_key="a0"))
        run = agent.enqueue_library(db, "knowledge", "incremental")
    adapter = LibraryAdapter(factory, run.id)

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    assert adapter.peak == 3
    assert api.get(f"/agent/runs/{run.id}")["result"]["tasks_processed"] == 452


def test_report_scope_previous_template_and_output(api, factory, config):
    work = api.post("/lists", name="工作")
    secret = api.post("/lists", name="不纳入", knowledge_scope="excluded")
    tasks = [
        api.task(title, list_id=list_id)
        for title, list_id in (
            ("工作哨兵", work["id"]),
            ("个人哨兵", api.get("/lists")[0]["id"]),
            ("秘密哨兵", secret["id"]),
        )
    ]
    api.task("下周交付", list_id=work["id"], due_date="2026-10-06")
    api.patch("/settings", report_template_work="我的周报模板")
    with factory() as db:
        for row in tasks:
            task = db.get(Task, row["id"])
            task.status = "done"
            task.created_at = task.completed_at = datetime(2026, 9, 29, tzinfo=UTC)
        topic(db, "工作主题", [tasks[0]["id"]])
        db.add(Report(kind="work", start=date(2026, 9, 21), markdown="上期工作计划"))
        db.commit()
        work_prompt = report_prompt(db, "work", date(2026, 9, 28))
        assert all(
            s in work_prompt
            for s in ["工作哨兵", "下周交付", "工作主题", "我的周报模板", "上期工作计划"]
        )
        assert "个人哨兵" not in work_prompt and "秘密哨兵" not in work_prompt
        personal = report_prompt(db, "personal", date(2026, 9, 28))
        assert "个人哨兵" in personal and "工作哨兵" in personal and "秘密哨兵" not in personal
    run = api.post("/reports", kind="work", start="2026-10-01")
    adapter = LibraryAdapter(factory, run["id"])

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "succeeded"
    reports = api.get("/reports", start="2026-09-28")
    assert reports["runs"] == []
    assert reports["reports"][0]["id"] == saved["result"]["report_id"]
    assert (config.data_dir / "agent/global/reports/2026-W40-工作.md").read_text() == reports[
        "reports"
    ][0]["markdown"]


def test_topic_context_in_task_runs(api, factory, config):
    task = api.task("当前任务")
    other = api.task("相关任务")
    hidden = api.post("/lists", name="秘密", knowledge_scope="excluded")
    secret = api.task("秘密哨兵", list_id=hidden["id"])
    with factory() as db:
        row = topic(db, "项目上下文", [task["id"], other["id"], secret["id"]])
        row.summary, row.status = "摘要" * 400, "在推进"
        db.commit()
    run = api.post(f"/tasks/{task['id']}/agent/refine")
    runner = Runner(factory, config, FakeAdapter())
    prompt = runner.prepare(run["id"])[1]
    assert "项目上下文" in prompt and "在推进" in prompt and "相关任务" in prompt
    assert "摘要" * 301 not in prompt and "秘密哨兵" not in prompt


@pytest.mark.parametrize("failure", ["invalid", "timeout", "shutdown"])
def test_library_failure_and_shutdown(api, factory, config, failure):
    api.task("项目")
    run = api.post("/knowledge/refresh")
    adapter = FakeAdapter(TurnOutcome(None, "completed", "{}"))
    entered = asyncio.Event()
    original = adapter.run_turn

    async def turn(**kwargs):
        entered.set()
        if failure == "timeout":
            raise TimeoutError
        if failure == "shutdown":
            await asyncio.sleep(30)
        return await original(**kwargs)

    adapter.run_turn = turn

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.tick()
        if failure == "shutdown":
            await entered.wait()
            await runner.close()
        else:
            await asyncio.gather(*runner.active.values())
            await runner.close()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == ("cancelled" if failure == "shutdown" else "failed")
    assert saved["commit_before"] is saved["commit_after"] is None
    assert not list((config.data_dir / "agent/global").glob("wiki/*.md"))


def test_global_restart_recovery_and_report_auth(api, factory, config):
    first = api.post("/knowledge/refresh")
    with factory() as db:
        db.get(AgentRun, first["id"]).status = "running"
        db.commit()
    report = api.post("/reports", kind="personal", start="2026-09-28")
    adapter = LibraryAdapter(factory, report["id"], "report")

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        assert api.get(f"/agent/runs/{first['id']}")["status"] == "failed"
        await runner.execute(runner.claim())
        assert api.get(f"/agent/runs/{report['id']}")["status"] == "waiting_auth"
        await runner.set_auth("ok")
        await runner.execute(runner.claim())
        assert api.get(f"/agent/runs/{report['id']}")["status"] == "succeeded"
        await runner.close()

    asyncio.run(scenario())
