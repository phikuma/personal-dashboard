import asyncio
import json
from datetime import date

from app.models import AgentRun, Task
from app.runner.codex_adapter import TurnOutcome
from app.runner.main import Runner
from app.schemas.agent import RefineOutput
from app.services.agent import apply_refine
from tests.test_runner import RESULT, FakeAdapter

DAY = date(2026, 9, 29)


def output(**values):
    return RefineOutput.model_validate({**RESULT, **values})


def children(api, task):
    return [
        t["title"]
        for t in api.get("/tasks", list_id=task["list_id"])
        if t["parent_id"] == task["id"]
    ]


def test_fills_empty_fields(api, factory):
    work = api.post("/tags", name="工作")
    task = api.task("写季度报告")
    other = api.task("收集数据")
    with factory() as db:
        result = apply_refine(
            db,
            db.get(Task, task["id"]),
            output(
                priority=5,
                due="2026-10-03",
                tags=["工作", "新标签"],
                subtasks=["起草", "起草", "发送"],
                details="背景：上季度的模板在云盘",
                related=[
                    {"task_id": other["id"], "relation": "before", "reason": "要先有数据"},
                    {"task_id": other["id"], "relation": "related", "reason": "重复"},
                    {"task_id": task["id"], "relation": "duplicate", "reason": "自己"},
                    {"task_id": "missing", "relation": "related", "reason": "不存在"},
                ],
            ),
            None,
            DAY,
        )
        db.commit()
    current = api.get(f"/tasks/{task['id']}")
    assert (current["priority"], current["is_all_day"], current["due_date"]) == (
        5,
        True,
        "2026-10-03",
    )
    assert current["tag_ids"] == [work["id"]] and current["assignee"] == "me"
    block = (
        "—— Agent 补充 9/29 ——\n背景：上季度的模板在云盘\n"
        "相关任务：\n- 收集数据（前置）：要先有数据"
    )
    assert current["content"] == block
    assert children(api, task) == ["起草", "发送"]
    assert [(r.task_id, r.title) for r in result.related] == [(other["id"], "收集数据")]
    applied = result.applied
    assert (applied.priority, applied.due_date, applied.tag_ids) == (
        5,
        date(2026, 10, 3),
        [work["id"]],
    )
    assert len(applied.subtask_ids) == 2 and applied.content_block == block


def test_keeps_what_the_user_set(api, factory):
    mine = api.post("/tags", name="我的")
    api.post("/tags", name="工作")
    task = api.task(
        "任务", content="原描述", priority=3, due_date="2026-10-01", tag_ids=[mine["id"]]
    )
    api.task("起草", parent_id=task["id"])
    with factory() as db:
        result = apply_refine(
            db,
            db.get(Task, task["id"]),
            output(priority=5, due="2026-10-03", tags=["工作"], subtasks=["起草", "发送"]),
            None,
            DAY,
        )
        db.commit()
    current = api.get(f"/tasks/{task['id']}")
    assert (current["priority"], current["due_date"], current["tag_ids"]) == (
        3,
        "2026-10-01",
        [mine["id"]],
    )
    assert current["content"] == "原描述\n\n—— Agent 补充 9/29 ——\n上季度已有草稿"
    assert children(api, task) == ["起草", "发送"]
    applied = result.applied
    assert (applied.priority, applied.due_date, applied.tag_ids) == (None, None, [])
    assert len(applied.subtask_ids) == 1


def test_rerun_replaces_its_block_unless_edited(api, factory):
    task = api.task("任务", content="原描述")
    with factory() as db:
        first = apply_refine(db, db.get(Task, task["id"]), output(details="第一次"), None, DAY)
        db.commit()
        second = apply_refine(
            db, db.get(Task, task["id"]), output(details="第二次"), first.applied.content_block, DAY
        )
        db.commit()
    assert api.get(f"/tasks/{task['id']}")["content"] == "原描述\n\n—— Agent 补充 9/29 ——\n第二次"
    api.patch(f"/tasks/{task['id']}", content="原描述\n\n—— Agent 补充 9/29 ——\n第二次（改过）")
    with factory() as db:
        apply_refine(
            db,
            db.get(Task, task["id"]),
            output(details="第三次"),
            second.applied.content_block,
            DAY,
        )
        db.commit()
    assert api.get(f"/tasks/{task['id']}")["content"].endswith(
        "第二次（改过）\n\n—— Agent 补充 9/29 ——\n第三次"
    )
    with factory() as db:
        empty = apply_refine(db, db.get(Task, task["id"]), output(details=""), None, DAY)
    assert empty.applied.content_block is None


def test_deleted_task_is_left_alone(api, factory):
    task = api.task("任务")
    api.delete(f"/tasks/{task['id']}")
    with factory() as db:
        result = apply_refine(
            db, db.get(Task, task["id"]), output(priority=5, subtasks=["起草"]), None, DAY
        )
        db.commit()
        assert db.get(Task, task["id"]).priority == 0
    assert result.applied.subtask_ids == [] and result.applied.content_block is None


def test_runner_replaces_previous_block_and_survives_apply_errors(
    api, factory, config, monkeypatch
):
    task = api.task("任务", content="原描述")

    def run(details):
        run = api.post(f"/tasks/{task['id']}/agent/refine")
        adapter = FakeAdapter(
            TurnOutcome("t", "completed", json.dumps({**RESULT, "details": details}))
        )

        async def scenario():
            runner = Runner(factory, config, adapter)
            await runner.start()
            await runner.execute(runner.claim())
            await runner.close()

        asyncio.run(scenario())
        return api.get(f"/agent/runs/{run['id']}")

    assert run("第一次")["status"] == "succeeded"
    assert run("第二次")["status"] == "succeeded"
    assert api.get(f"/tasks/{task['id']}")["content"].count("Agent 补充") == 1

    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.runner.main.apply_refine", broken)
    failed = run("第三次")
    assert (failed["status"], failed["error"], failed["result"]) == ("failed", "更新任务失败", None)
    with factory() as db:
        assert db.get(AgentRun, failed["id"]).finished_at is not None
        assert "第二次" in db.get(Task, task["id"]).content


def test_handoff_advice_is_kept_and_optional(api, factory):
    task = api.task("任务")
    advice = {"suggested": True, "reason": "要写一份报告"}
    with factory() as db:
        result = apply_refine(db, db.get(Task, task["id"]), output(handoff=advice), None, DAY)
    assert result.handoff.model_dump() == advice
    old = {key: value for key, value in RESULT.items() if key != "handoff"}
    assert RefineOutput.model_validate(old).handoff is None
