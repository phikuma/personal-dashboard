from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.types import utcnow
from app.models import (
    AgentRun,
    FocusSession,
    KnowledgeEntity,
    Task,
    TaskCompletion,
    TaskEntity,
    TaskTopic,
    Topic,
    TopicEntity,
)
from app.services import knowledge as k


def extract(db, task_ids, names):
    return k.apply_extraction(
        db,
        {
            "tasks": [
                {"id": id, "entities": [{"name": name, "kind": "project"} for name in names]}
                for id in task_ids
            ]
        },
    )


def topic(db, name, task_ids=(), entities=()):
    row = Topic(name=name, description="项目进展")
    db.add(row)
    db.flush()
    db.add_all(TopicEntity(topic_id=row.id, entity_id=id) for id in entities)
    db.add_all(TaskTopic(task_id=id, topic_id=row.id, source="llm") for id in task_ids)
    db.flush()
    return row


def test_extraction_scope_aliases_manual_and_versions(api, factory):
    hidden = api.post("/lists", name="隐私", knowledge_scope="excluded")
    excluded = api.task("秘密", list_id=hidden["id"])
    task = api.task("项目")
    deleted = api.task("删除")
    api.delete(f"/tasks/{deleted['id']}")
    with factory() as db:
        manual = KnowledgeEntity(name="人工", kind="topic", aliases=[])
        existing = KnowledgeEntity(name="标准", kind="system", aliases=["简称"])
        db.add_all([manual, existing])
        db.flush()
        db.add(TaskEntity(task_id=task["id"], entity_id=manual.id, source="manual"))
        before = db.get(Task, task["id"]).updated_at
        assert extract(db, [task["id"], excluded["id"], deleted["id"]], ["简称"]) == 1
        db.commit()
        assert db.get(Task, task["id"]).updated_at == before
        assert k.pending(db) == []
        assert {e.name for e in k.entity_vocabulary(db)} == {"人工", "标准"}
        extract(db, [task["id"]], ["新实体"])
        db.commit()
        assert {e.name for e in k.entity_vocabulary(db)} == {"人工", "新实体"}
        assert db.get(TaskEntity, (task["id"], manual.id)).source == "manual"
        current = db.get(Task, task["id"])
        current.title = "修改"
        db.commit()
        assert [t.id for t in k.pending(db)] == [task["id"]]
        assert (
            k.apply_extraction(
                db, {"tasks": [{"id": task["id"], "entities": []}]}, {task["id"]: before}
            )
            == 0
        )


def test_merge_remaps_and_stable_topic_archive(api, factory):
    task = api.task()
    with factory() as db:
        extract(db, [task["id"]], ["A", "B", "噪音"])
        entities = list(db.scalars(select(KnowledgeEntity).order_by(KnowledgeEntity.name)))
        first = topic(db, "旧名", [task["id"]], [e.id for e in entities])
        empty = topic(db, "空主题")
        result = {
            "entities": [{"name": "标准", "kind": "project", "aliases": ["A", "B"]}],
            "topics": [{"name": "新名", "description": "新描述", "entities": ["标准"]}],
        }
        k.apply_merge(db, result)
        db.commit()
        assert db.get(Topic, first.id).name == "新名"
        assert db.get(Topic, empty.id).archived_at
        canonical = db.scalar(select(KnowledgeEntity).where(KnowledgeEntity.name == "标准"))
        assert canonical.aliases == ["A", "B"]
        assert len(list(db.scalars(select(TaskEntity)))) == 1
        assert k.defining(db, first.id) == {canonical.id}
        k.apply_merge(db, result)
        db.commit()
        assert len(list(db.scalars(select(Topic)))) == 2
        assert len(list(db.scalars(select(KnowledgeEntity)))) == 1


def test_recall_high_frequency_and_reverification(api, factory):
    tasks = [api.task(str(i)) for i in range(27)]
    with factory() as db:
        extract(db, [t["id"] for t in tasks], ["高频"])
        extract(db, [tasks[0]["id"]], ["高频", "低频"])
        ents = {e.name: e.id for e in k.entity_vocabulary(db)}
        high = topic(db, "单高频", entities=[ents["高频"]])
        mixed = topic(db, "低频召回", entities=ents.values())
        assert k.recall(db, high.id) == []
        assert [t.id for t in k.recall(db, mixed.id)] == [tasks[0]["id"]]
        # Two high-frequency entities also recall.
        extract(db, [t["id"] for t in tasks], ["高频", "另一个高频"])
        other = db.scalar(select(KnowledgeEntity.id).where(KnowledgeEntity.name == "另一个高频"))
        db.add(TopicEntity(topic_id=high.id, entity_id=other))
        db.flush()
        assert len(k.recall(db, high.id)) == 27
        result = {
            "tasks": [
                {"id": tasks[0]["id"], "keep": True, "reason": "项目步骤"},
                {"id": tasks[1]["id"], "keep": False, "reason": "同类但无关"},
            ]
        }
        assert k.apply_verification(db, high.id, result)
        db.commit()
        assert len(k.recall(db, high.id)) == 25
        assert db.get(TaskTopic, (tasks[1]["id"], high.id)).rejected
        k.manual(db, high.id, tasks[0]["id"], rejected=True)
        k.manual(db, high.id, tasks[1]["id"])
        for task in tasks[:2]:
            db.get(Task, task["id"]).title += "修改"
        db.commit()
        k.apply_verification(db, high.id, result)
        db.commit()
        assert db.get(TaskTopic, (tasks[0]["id"], high.id)).rejected
        assert not db.get(TaskTopic, (tasks[1]["id"], high.id)).rejected
        assert all(t.id not in {tasks[0]["id"], tasks[1]["id"]} for t in k.recall(db, high.id))


def test_overview_events_weeks_edges_scope_and_detail(api, factory):
    now = datetime(2026, 9, 28, 4, tzinfo=UTC)  # Monday, noon Shanghai
    work = api.post("/lists", name="工作")
    hidden = api.post("/lists", name="隐私", knowledge_scope="excluded")
    a = api.task("A", list_id=work["id"])
    b = api.task("B")
    secret = api.task("秘密", list_id=hidden["id"])
    with factory() as db:
        for id in (a["id"], b["id"], secret["id"]):
            task = db.get(Task, id)
            task.created_at = now - timedelta(days=100)
        db.get(Task, a["id"]).status = "done"
        db.get(Task, a["id"]).completed_at = now
        db.get(Task, b["id"]).created_at = now - timedelta(days=1)
        one = topic(db, "一", [a["id"], b["id"], secret["id"]])
        two = topic(db, "二", [a["id"]])
        excluded = topic(db, "隐私主题", [secret["id"]])
        empty = topic(db, "空")
        archived = topic(db, "归档", [a["id"]])
        archived.archived_at = now
        db.add_all(
            [
                TaskCompletion(task_id=a["id"], occurrence=now.date(), completed_at=now),
                AgentRun(task_id=a["id"], kind="execute", status="failed", finished_at=now),
                FocusSession(
                    task_id=a["id"],
                    mode="stopwatch",
                    status="completed",
                    started_at=now,
                    ended_at=now,
                    focus_seconds=3000,
                ),
            ]
        )
        db.commit()
        view = k.overview(db, 30, now)
        assert [t["id"] for t in view["topics"]] == [one.id, two.id]
        first = view["topics"][0]
        assert first["activity"] == pytest.approx(4.5 + 0.5 * 0.5**0.1)
        assert first["scope"] == "work" and first["task_count"] == 2 and first["open_count"] == 1
        assert first["weeks"] == [0] * 10 + [1, 4]
        assert first["last_active"] == now.date()
        assert view["edges"] == [
            {"source": min(one.id, two.id), "target": max(one.id, two.id), "weight": 1}
        ]
        detail = k.detail(db, one.id)
        assert [t.title for t in detail.tasks] == ["A", "B"]
        assert detail.neighbors[0].weight == 1
        for id in (excluded.id, empty.id, archived.id):
            with pytest.raises(HTTPException):
                k.detail(db, id)
        with pytest.raises(HTTPException):
            k.topic_refs(db, secret["id"])
        assert "秘密" not in str(view)
        assert len(first["weeks"]) == 12


def test_endpoints_conflicts_templates_and_scope(api, client, factory):
    assert api.get("/lists")[0]["knowledge_scope"] == "personal"
    work = api.post("/lists", name="工作")
    assert work["knowledge_scope"] == "work"
    assert (
        api.patch(f"/lists/{work['id']}", knowledge_scope="excluded")["knowledge_scope"]
        == "excluded"
    )
    assert (
        client.patch(f"/api/v1/lists/{work['id']}", json={"knowledge_scope": None}).status_code
        == 422
    )
    default = api.get("/settings")["report_template_work"]
    assert "下周计划" in default
    assert api.patch("/settings", report_template_work="自定义")["report_template_work"] == "自定义"
    assert api.patch("/settings", report_template_work=None)["report_template_work"] == default
    task = api.task("主题任务")
    with factory() as db:
        row = topic(db, "主题", [task["id"]])
        db.commit()
        tid = row.id
    assert api.get(f"/tasks/{task['id']}/topics") == [{"id": tid, "name": "主题"}]
    api.delete(f"/topics/{tid}/tasks/{task['id']}")
    assert api.get(f"/tasks/{task['id']}/topics") == []
    api.post(f"/topics/{tid}/tasks", task_id=task["id"])
    assert api.get(f"/topics/{tid}")["tasks"][0]["source"] == "manual"
    run = api.post("/knowledge/refresh")
    assert run["task_id"] is run["task_title"] is None
    assert client.post("/api/v1/knowledge/refresh").status_code == 409
    assert api.get("/knowledge")["run"]["id"] == run["id"]
    api.post(f"/agent/runs/{run['id']}/cancel")
    assert api.get("/knowledge")["run"] is None
    report = api.post("/reports", kind="work", start="2026-09-30")
    assert report["occurrence"] == "2026-09-28"
    assert (
        client.post("/api/v1/reports", json={"kind": "work", "start": "2026-10-04"}).status_code
        == 409
    )
    api.post("/reports", kind="personal", start="2026-09-28")
    assert len(api.get("/reports", start="2026-10-01")["runs"]) == 2
    assert api.get("/overview")["topics"][0]["id"] == tid


def test_nightly_schedule(api, factory):
    from app.services.scheduler import knowledge_tick

    task = api.task()
    with factory() as db:
        topic(db, "主题", [task["id"]])
        db.commit()
    now = utcnow().replace(hour=19, minute=30, second=0)
    knowledge_tick(factory, now - timedelta(minutes=1))
    assert api.get("/knowledge")["run"] is None
    knowledge_tick(factory, now)
    first = api.get("/knowledge")["run"]
    assert first["message"] == "incremental"
    knowledge_tick(factory, now)
    assert api.get("/knowledge")["run"]["id"] == first["id"]


def test_changed_task_reverified_and_scope_change_clears_summary(api, factory):
    work = api.post("/lists", name="工作")
    task = api.task("工作内容", list_id=work["id"])
    visible = api.task("仍然可见")
    with factory() as db:
        extract(db, [task["id"], visible["id"]], ["项目"])
        entity = k.entity_vocabulary(db)[0]
        tp = topic(db, "项目", [visible["id"]], [entity.id])
        tid = tp.id
        kept = {"tasks": [{"id": task["id"], "keep": True, "reason": "相关"}]}
        k.apply_verification(db, tid, kept)
        k.apply_story(
            db, tid, {"summary": "工作内容", "timeline": [], "status": "工作内容", "open_items": []}
        )
        db.commit()
        assert task["id"] not in {t.id for t in k.recall(db, tid)}
        db.get(Task, task["id"]).content = "已改为别的事情"
        db.commit()
        assert task["id"] in {t.id for t in k.recall(db, tid)}
        assert k.apply_verification(
            db, tid, {"tasks": [{"id": task["id"], "keep": False, "reason": "已无关"}]}
        )
        db.commit()
        assert db.get(TaskTopic, (task["id"], tid)).rejected
        k.manual(db, tid, task["id"])
    api.patch(f"/lists/{work['id']}", knowledge_scope="excluded")
    detail = api.get(f"/topics/{tid}")
    assert detail["summary"] == "" and detail["status"] is None
    assert [t["task_id"] for t in detail["tasks"]] == [visible["id"]]
    with factory() as db:
        assert db.get(TaskTopic, (task["id"], tid)).source == "manual"
        assert "工作内容" not in k.context(db, visible["id"])


def test_overview_window_query_values(client):
    for window in (14, 30, 90):
        response = client.get("/api/v1/overview", params={"window": window})
        assert response.status_code == 200, response.text
        assert response.json()["window"] == window
    assert client.get("/api/v1/overview", params={"window": 7}).status_code == 422


def test_task_topics_empty_outside_scope(api, factory):
    hidden = api.post("/lists", name="私事", knowledge_scope="excluded")
    task = api.task("复诊", list_id=hidden["id"])
    assert api.get(f"/tasks/{task['id']}/topics") == []


def test_prompt_rows_trim_long_notes(api, factory):
    from app.runner.library import CONTENT_CHARS, rows

    task = api.task("会议纪要", content="长" * 5000)
    with factory() as db:
        line = rows(db, [db.get(Task, task["id"])])
    assert line.count("长") == CONTENT_CHARS


def test_single_task_topics_archived_unless_pinned(api, factory):
    one, two, three = (api.task(t)["id"] for t in ("甲", "乙", "丙"))
    with factory() as db:
        pair = topic(db, "成对", [one, two])
        lone = topic(db, "孤立", [three])
        pinned = topic(db, "手动", [])
        db.add(TaskTopic(task_id=three, topic_id=pinned.id, source="manual"))
        k.archive_empty(db)
        db.commit()
        assert pair.archived_at is None and pinned.archived_at is None
        assert lone.archived_at is not None


def test_merge_archives_topics_it_no_longer_names(api, factory):
    a, b = api.task("甲")["id"], api.task("乙")["id"]
    with factory() as db:
        extract(db, [a, b], ["标准"])
        old = topic(db, "旧线", [a, b])
        kept = topic(db, "手动线", [])
        db.add(TaskTopic(task_id=a, topic_id=kept.id, source="manual"))
        k.apply_merge(
            db,
            {
                "entities": [{"name": "标准", "kind": "project", "aliases": []}],
                "topics": [{"name": "新线", "description": "", "entities": ["标准"]}],
            },
        )
        db.commit()
        assert db.get(Topic, old.id).archived_at is not None
        assert db.get(Topic, kept.id).archived_at is None
