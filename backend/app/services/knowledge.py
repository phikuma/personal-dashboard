from collections import Counter, defaultdict
from datetime import timedelta
from itertools import combinations
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update

from app.core.types import utcnow
from app.models import (
    AgentRun,
    FocusSession,
    KnowledgeEntity,
    Report,
    Settings,
    Task,
    TaskCompletion,
    TaskEntity,
    TaskList,
    TaskTopic,
    Topic,
    TopicEntity,
)
from app.schemas.knowledge import KnowledgeStatus, TopicDetail
from app.services import agent

ACTIVE = ("queued", "running", "waiting_auth")


def scoped_tasks(scopes=("work", "personal")):
    return (
        select(Task)
        .join(TaskList)
        .where(
            Task.deleted_at.is_(None),
            TaskList.deleted_at.is_(None),
            TaskList.knowledge_scope.in_(scopes),
        )
    )


def pending(db):
    return list(
        db.scalars(
            scoped_tasks()
            .where(or_(Task.knowledge_at.is_(None), Task.knowledge_at < Task.updated_at))
            .order_by(Task.created_at, Task.id)
        )
    )


def visible_task(db, id):
    task = db.scalar(scoped_tasks().where(Task.id == id))
    if task is None:
        raise HTTPException(404, "任务不存在或不在知识范围内")
    return task


def entity_vocabulary(db):
    ids = scoped_tasks().with_only_columns(Task.id)
    return list(
        db.scalars(
            select(KnowledgeEntity)
            .join(TaskEntity)
            .where(TaskEntity.task_id.in_(ids))
            .distinct()
            .order_by(KnowledgeEntity.name)
        )
    )


def apply_extraction(db, result, versions=None):
    entities = list(db.scalars(select(KnowledgeEntity)))
    lookup = {name: e for e in entities for name in e.aliases}
    lookup.update({e.name: e for e in entities})
    count = 0
    for item in result["tasks"]:
        task = db.scalar(scoped_tasks().where(Task.id == item["id"]))
        if task is None or (versions is not None and versions.get(task.id) != task.updated_at):
            continue
        db.execute(
            delete(TaskEntity).where(TaskEntity.task_id == task.id, TaskEntity.source == "llm")
        )
        for value in item["entities"]:
            entity = lookup.get(value["name"])
            if entity is None:
                entity = KnowledgeEntity(name=value["name"], kind=value["kind"], aliases=[])
                db.add(entity)
                db.flush()
                lookup[entity.name] = entity
            if db.get(TaskEntity, (task.id, entity.id)) is None:
                db.add(TaskEntity(task_id=task.id, entity_id=entity.id, source="llm"))
                db.flush()
        # Processing metadata must not change the task's content revision.
        db.execute(
            update(Task)
            .where(Task.id == task.id)
            .values(knowledge_at=utcnow(), updated_at=task.updated_at)
        )
        count += 1
    return count


def defining(db, topic_id):
    return set(db.scalars(select(TopicEntity.entity_id).where(TopicEntity.topic_id == topic_id)))


def members(db, topic_id):
    return list(
        db.scalars(
            scoped_tasks()
            .join(TaskTopic, TaskTopic.task_id == Task.id)
            .where(TaskTopic.topic_id == topic_id, TaskTopic.rejected.is_(False))
            .order_by(Task.created_at, Task.id)
        )
    )


def pinned(db, topic_id):
    return db.scalar(
        select(TaskTopic.task_id)
        .where(
            TaskTopic.topic_id == topic_id,
            TaskTopic.source == "manual",
            TaskTopic.rejected.is_(False),
        )
        .limit(1)
    )


def archive_empty(db):
    """A line of work needs two tasks or more; one-offs leave the overview unless pinned."""
    for topic in db.scalars(select(Topic)):
        if len(members(db, topic.id)) < 2 and not pinned(db, topic.id):
            topic.archived_at = topic.archived_at or utcnow()


def apply_merge(db, result):
    for value in result["entities"]:
        names = {value["name"], *value["aliases"]}
        existing = list(db.scalars(select(KnowledgeEntity)))
        matches = [e for e in existing if names & {e.name, *e.aliases}]
        target = next((e for e in matches if e.name == value["name"]), None)
        if target is None:
            target = (
                matches[0]
                if matches
                else KnowledgeEntity(name=value["name"], kind=value["kind"], aliases=[])
            )
            db.add(target)
            db.flush()
        for other in matches:
            names.update([other.name, *other.aliases])
            if other.id == target.id:
                continue
            for link in list(
                db.scalars(select(TaskEntity).where(TaskEntity.entity_id == other.id))
            ):
                saved = db.get(TaskEntity, (link.task_id, target.id))
                if saved is None:
                    db.add(
                        TaskEntity(task_id=link.task_id, entity_id=target.id, source=link.source)
                    )
                elif link.source == "manual":
                    saved.source = "manual"
                db.flush()
            for link in list(
                db.scalars(select(TopicEntity).where(TopicEntity.entity_id == other.id))
            ):
                if db.get(TopicEntity, (link.topic_id, target.id)) is None:
                    db.add(TopicEntity(topic_id=link.topic_id, entity_id=target.id))
                    db.flush()
            db.delete(other)
            db.flush()
        target.name, target.kind = value["name"], value["kind"]
        target.aliases = sorted(names - {target.name})
        db.flush()
    lookup = {
        name: e.id for e in db.scalars(select(KnowledgeEntity)) for name in [e.name, *e.aliases]
    }
    existing = list(db.scalars(select(Topic).order_by(Topic.created_at, Topic.id)))
    used = set()
    for value in result["topics"]:
        ids = {lookup[name] for name in value["entities"] if name in lookup}
        available = [t for t in existing if t.id not in used]
        topic = next((t for t in available if t.name == value["name"]), None)
        if topic is None:
            scores = [
                (len(ids & defining(db, t.id)) / len(ids | defining(db, t.id)), t)
                for t in available
                if ids | defining(db, t.id)
            ]
            scores.sort(key=lambda pair: -pair[0])
            topic = scores[0][1] if scores and scores[0][0] >= 0.5 else None
        if topic is None:
            topic = Topic(name=value["name"])
            db.add(topic)
            db.flush()
        used.add(topic.id)
        if (
            topic.name != value["name"]
            or topic.description != value["description"]
            or defining(db, topic.id) != ids
        ):
            topic.membership_changed_at = utcnow()
        topic.name, topic.description, topic.archived_at = value["name"], value["description"], None
        db.execute(delete(TopicEntity).where(TopicEntity.topic_id == topic.id))
        db.add_all(TopicEntity(topic_id=topic.id, entity_id=id) for id in ids)
        db.flush()
    # The merge returns the whole set: a topic it no longer names is superseded, and its tasks
    # get recalled into the new topics. Topics you pinned tasks to by hand stay.
    for topic in existing:
        if topic.id not in used and not pinned(db, topic.id):
            topic.archived_at = topic.archived_at or utcnow()
    canonical_names = {item["name"] for item in result["entities"]}
    for entity in entity_vocabulary(db):
        if entity.name not in canonical_names and not db.scalar(
            select(TaskEntity.task_id)
            .where(TaskEntity.entity_id == entity.id, TaskEntity.source == "manual")
            .limit(1)
        ):
            db.delete(entity)
    db.flush()
    return used


def recall(db, topic_id):
    tasks = list(db.scalars(scoped_tasks()))
    task_ids = {t.id for t in tasks}
    links = list(db.scalars(select(TaskEntity).where(TaskEntity.task_id.in_(task_ids))))
    counts = Counter(link.entity_id for link in links)
    high = {id for id, n in counts.items() if n > max(25, 0.04 * len(tasks))}
    definitions = defining(db, topic_id)
    task_entities = defaultdict(set)
    for link in links:
        task_entities[link.task_id].add(link.entity_id)
    rows = {
        r.task_id: r for r in db.scalars(select(TaskTopic).where(TaskTopic.topic_id == topic_id))
    }
    candidates = []
    for task in tasks:
        row = rows.get(task.id)
        if row and (
            row.source == "manual" or (row.verified_at and task.updated_at <= row.verified_at)
        ):
            continue
        overlap = definitions & task_entities[task.id]
        # Existing members must also be checked if edits removed their defining entities.
        if overlap - high or len(overlap) >= 2 or (row and not row.rejected):
            candidates.append(task)
    return sorted(candidates, key=lambda t: (t.created_at, t.id))


def apply_verification(db, topic_id, result, versions=None):
    topic = db.get(Topic, topic_id)
    changed = False
    for item in result["tasks"]:
        task = db.scalar(scoped_tasks().where(Task.id == item["id"]))
        if task is None or (versions is not None and versions.get(task.id) != task.updated_at):
            continue
        row = db.get(TaskTopic, (task.id, topic_id))
        if row and row.source == "manual":
            continue
        if row and row.verified_at and task.updated_at <= row.verified_at:
            continue
        kept = item["keep"]
        changed |= (row is None and kept) or (row is not None and row.rejected == kept)
        if row is None:
            row = TaskTopic(task_id=task.id, topic_id=topic_id, source="llm")
            db.add(row)
        row.rejected, row.reason, row.verified_at = not kept, item["reason"], utcnow()
    if changed:
        topic.membership_changed_at = utcnow()
        if members(db, topic_id):
            topic.archived_at = None
    db.flush()
    return changed


def apply_story(db, topic_id, story):
    topic = db.get(Topic, topic_id)
    topic.summary = (
        story["summary"]
        + "\n\n## 时间线\n\n"
        + "\n".join(f"- {item['date']}：{item['event']}" for item in story["timeline"])
    )
    topic.status, topic.open_items = story["status"], story["open_items"]
    topic.summarized_at = utcnow()
    return (
        f"# {topic.name}\n\n{topic.summary}\n\n## 现状\n\n{topic.status}\n\n## 未完成\n\n"
        + "\n".join(f"- {s}" for s in topic.open_items)
    )


def topic_refs(db, task_id):
    visible_task(db, task_id)
    return [
        {"id": t.id, "name": t.name}
        for t in db.scalars(
            select(Topic)
            .join(TaskTopic)
            .where(
                TaskTopic.task_id == task_id,
                TaskTopic.rejected.is_(False),
                Topic.archived_at.is_(None),
            )
            .order_by(Topic.name, Topic.id)
        )
    ]


def visible_topics(db):
    ids = scoped_tasks().with_only_columns(Task.id)
    return list(
        db.scalars(
            select(Topic)
            .join(TaskTopic)
            .where(
                Topic.archived_at.is_(None),
                TaskTopic.rejected.is_(False),
                TaskTopic.task_id.in_(ids),
            )
            .distinct()
            .order_by(Topic.name, Topic.id)
        )
    )


def detail(db, id):
    topic = db.get(Topic, id)
    tasks = members(db, id)
    if topic is None or topic.archived_at or not tasks:
        raise HTTPException(404, "主题不存在或没有可见任务")
    ids = {task.id for task in tasks}
    neighbors = []
    for other in visible_topics(db):
        if other.id != id:
            weight = len(ids & {t.id for t in members(db, other.id)})
            if weight:
                neighbors.append(dict(id=other.id, name=other.name, weight=weight))
    return TopicDetail(
        id=topic.id,
        name=topic.name,
        description=topic.description,
        summary=topic.summary,
        status=topic.status,
        open_items=topic.open_items,
        updated_at=topic.updated_at,
        entities=list(
            db.scalars(select(KnowledgeEntity).join(TopicEntity).where(TopicEntity.topic_id == id))
        ),
        tasks=[
            dict(
                task_id=t.id,
                title=t.title,
                status=t.status,
                list_name=db.get(TaskList, t.list_id).name,
                created_at=t.created_at,
                completed_at=t.completed_at,
                source=db.get(TaskTopic, (t.id, id)).source,
                reason=db.get(TaskTopic, (t.id, id)).reason,
            )
            for t in tasks
        ],
        neighbors=sorted(neighbors, key=lambda n: (-n["weight"], n["id"])),
    )


def manual(db, topic_id, task_id, rejected=False):
    visible_task(db, task_id)
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(404, "主题不存在")
    row = db.get(TaskTopic, (task_id, topic_id))
    if row is None:
        row = TaskTopic(task_id=task_id, topic_id=topic_id)
        db.add(row)
    row.source, row.rejected, row.verified_at = "manual", rejected, utcnow()
    row.reason = "手动移除" if rejected else "手动加入"
    topic.membership_changed_at = utcnow()
    if not rejected:
        topic.archived_at = None
    db.commit()


def status(db):
    run = db.scalar(
        select(AgentRun).where(AgentRun.kind == "knowledge", AgentRun.status.in_(ACTIVE))
    )
    last = db.scalar(
        select(AgentRun.finished_at)
        .where(
            AgentRun.kind == "knowledge",
            AgentRun.message == "refresh",
            AgentRun.status == "succeeded",
        )
        .order_by(AgentRun.finished_at.desc())
        .limit(1)
    )
    return KnowledgeStatus(
        entities=len(entity_vocabulary(db)),
        topics=len(visible_topics(db)),
        pending_tasks=len(pending(db)),
        last_refresh_at=last,
        run=agent.serialize(db, run) if run else None,
    )


def events(db):
    tasks = list(db.scalars(scoped_tasks()))
    ids = {t.id for t in tasks}
    rows = [(t.id, t.created_at, 0.5) for t in tasks]
    rows += [
        (t.id, t.completed_at, 1)
        for t in tasks
        if t.status in ("done", "wont_do") and t.completed_at
    ]
    rows += [
        (c.task_id, c.completed_at, 1)
        for c in db.scalars(select(TaskCompletion).where(TaskCompletion.task_id.in_(ids)))
    ]
    rows += [
        (r.task_id, r.finished_at, 0.5)
        for r in db.scalars(
            select(AgentRun).where(
                AgentRun.task_id.in_(ids),
                AgentRun.status.in_(agent.FINAL),
                AgentRun.finished_at.is_not(None),
            )
        )
    ]
    rows += [
        (f.task_id, f.started_at, f.focus_seconds / 1500)
        for f in db.scalars(
            select(FocusSession).where(
                FocusSession.task_id.in_(ids), FocusSession.status == "completed"
            )
        )
    ]
    return rows


def overview(db, window=30, now=None):
    now = now or utcnow()
    zone = ZoneInfo(db.get(Settings, 1).timezone)
    today = now.astimezone(zone).date()
    monday = today - timedelta(days=today.weekday())
    first_week = monday - timedelta(weeks=11)
    cutoff = today - timedelta(days=window - 1)
    activity = defaultdict(float)
    weeks = defaultdict(lambda: [0] * 12)
    last = {}
    active = set()
    for tid, at, weight in events(db):
        if at > now:
            continue
        day = at.astimezone(zone).date()
        last[tid] = max(last.get(tid, day), day)
        if day >= cutoff:
            activity[tid] += weight * 0.5 ** ((now - at).total_seconds() / 86400 / (window / 3))
            active.add(tid)
        week = (day - first_week).days // 7
        if 0 <= week < 12:
            weeks[tid][week] += 1
    nodes, memberships = [], {}
    for topic in visible_topics(db):
        tasks = members(db, topic.id)
        ids = {t.id for t in tasks}
        memberships[topic.id] = ids
        scopes = Counter(db.get(TaskList, t.list_id).knowledge_scope for t in tasks)
        nodes.append(
            dict(
                id=topic.id,
                name=topic.name,
                description=topic.description,
                status=topic.status,
                scope="personal" if scopes["personal"] > scopes["work"] else "work",
                activity=sum(activity[id] for id in ids),
                weeks=[sum(weeks[id][i] for id in ids) for i in range(12)],
                task_count=len(tasks),
                open_count=sum(t.status == "open" for t in tasks),
                last_active=max((last[id] for id in ids if id in last), default=None),
            )
        )
    nodes.sort(
        key=lambda n: (
            -n["activity"],
            -(n["last_active"].toordinal() if n["last_active"] else 0),
            n["id"],
        )
    )
    edges = [
        dict(source=a, target=b, weight=len(memberships[a] & memberships[b] & active))
        for a, b in combinations(sorted(memberships), 2)
        if memberships[a] & memberships[b] & active
    ]
    return dict(window=window, knowledge=status(db), topics=nodes, edges=edges)


def context(db, task_id):
    if db.scalar(scoped_tasks().where(Task.id == task_id)) is None:
        return ""
    lines = []
    for ref in topic_refs(db, task_id):
        topic = db.get(Topic, ref["id"])
        lines += [
            f"\n## 相关主题：{topic.name}",
            f"现状：{topic.status or '暂无'}",
            topic.summary[:600],
            "近期相关任务：",
        ]
        recent = sorted(
            (t for t in members(db, topic.id) if t.id != task_id),
            key=lambda t: (t.updated_at, t.id),
            reverse=True,
        )[:10]
        lines += [
            f"- {t.title}｜{t.status}｜{(t.completed_at or t.created_at).date()}" for t in recent
        ]
    return "\n".join(lines)


def monday(start):
    return start - timedelta(days=start.weekday())


def reports(db, start):
    start = monday(start)
    latest = {}
    for row in db.scalars(
        select(Report)
        .where(Report.start == start)
        .order_by(Report.created_at.desc(), Report.id.desc())
    ):
        latest.setdefault(
            row.kind,
            dict(
                id=row.id,
                kind=row.kind,
                start=row.start,
                markdown=row.markdown,
                generated_at=row.created_at,
                run_id=row.run_id,
            ),
        )
    runs = db.scalars(
        select(AgentRun).where(
            AgentRun.kind == "report",
            AgentRun.occurrence == start.isoformat(),
            AgentRun.status.in_(ACTIVE),
        )
    )
    return dict(reports=list(latest.values()), runs=[agent.serialize(db, r) for r in runs])


def scope_changed(db, list_id):
    ids = select(Task.id).where(Task.list_id == list_id)
    topic_ids = select(TaskTopic.topic_id).where(TaskTopic.task_id.in_(ids))
    for topic in db.scalars(select(Topic).where(Topic.id.in_(topic_ids))):
        topic.summary, topic.status, topic.open_items = "", None, []
        topic.summarized_at = None
        topic.membership_changed_at = utcnow()
    db.execute(
        update(Task).where(Task.id.in_(ids)).values(knowledge_at=None, updated_at=Task.updated_at)
    )
