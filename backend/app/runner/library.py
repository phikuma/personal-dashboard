import asyncio
import json
import re
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from openai_codex import Sandbox
from sqlalchemy import select

from app.models import AgentRun, Report, Settings, TaskEntity, TaskList, Topic
from app.runner import prompts as p
from app.runner.codex_adapter import TurnOutcome
from app.services import knowledge as k
from app.services import review


class TurnStopped(Exception):
    def __init__(self, outcome):
        self.outcome = outcome


def safe_name(name):
    value = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name).strip(" .") or "主题"
    return value.encode("utf-8")[:180].decode("utf-8", errors="ignore")


# Pasted-in essays make some notes thousands of characters long; the gist is enough here.
CONTENT_CHARS = 300
STORY_TASKS = 200


def rows(db, tasks):
    return "\n".join(
        json.dumps(
            dict(
                id=t.id,
                title=t.title,
                content=t.content[:CONTENT_CHARS],
                status=t.status,
                date=t.created_at.date().isoformat(),
                list=db.get(TaskList, t.list_id).name,
            ),
            ensure_ascii=False,
        )
        for t in tasks
    )


def validate(value, schema):
    kind = schema["type"]
    types = {"object": dict, "array": list, "string": str, "boolean": bool}
    if not isinstance(value, types[kind]) or ("enum" in schema and value not in schema["enum"]):
        raise ValueError("输出格式不符合要求")
    if kind == "object":
        if set(value) != set(schema["required"]):
            raise ValueError("输出字段不符合要求")
        for key, item in value.items():
            validate(item, schema["properties"][key])
    elif kind == "array":
        for item in value:
            validate(item, schema["items"])


class LibraryRun:
    def __init__(self, runner, id, event):
        self.runner, self.id, self.event = runner, id, event
        self.factory = runner.factory
        self.cwd = runner.home / "global"
        self.cwd.mkdir(parents=True, exist_ok=True)

    def check(self):
        if self.runner.cancelled(self.id):
            raise TurnStopped(TurnOutcome(None, "interrupted"))

    def progress(self, stage, done, total):
        with self.factory() as db:
            run = db.get(AgentRun, self.id)
            run.progress = dict(stage=stage, done=done, total=total)
            db.commit()
        self.event(
            dict(method="runner/progress", payload=dict(stage=stage, done=done, total=total))
        )

    async def ask(self, prompt, schema, effort="medium", instructions=p.KNOWLEDGE_INSTRUCTIONS):
        self.check()
        with self.factory() as db:
            run = db.get(AgentRun, self.id)
            run.prompt = prompt
            db.commit()
        outcome = await asyncio.wait_for(
            self.runner.adapter.run_turn(
                cwd=self.cwd,
                instructions=instructions,
                prompt=prompt,
                schema=schema,
                on_event=self.event,
                should_cancel=lambda: self.runner.cancelled(self.id),
                thread_id=None,
                sandbox=Sandbox.read_only,
                effort=effort,
            ),
            self.runner.config.agent_turn_timeout,
        )
        self.check()
        if outcome.status != "completed":
            raise TurnStopped(outcome)
        result = json.loads(outcome.final_text)
        validate(result, schema)
        return result

    async def batches(self, stage, jobs):
        self.progress(stage, 0, len(jobs))
        done = 0
        for offset in range(0, len(jobs), 3):
            self.check()
            outcomes = await asyncio.gather(
                *(job() for job in jobs[offset : offset + 3]), return_exceptions=True
            )
            for outcome in outcomes:
                if not isinstance(outcome, BaseException):
                    done += 1
                    self.progress(stage, done, len(jobs))
            failures = [o for o in outcomes if isinstance(o, BaseException)]
            if failures:
                unauthorized = next(
                    (
                        o
                        for o in failures
                        if isinstance(o, TurnStopped) and o.outcome.status == "unauthorized"
                    ),
                    None,
                )
                raise unauthorized or failures[0]

    async def knowledge(self, mode):
        with self.factory() as db:
            resume = db.get(AgentRun, self.id).progress
            tasks = k.pending(db)
            ids = [t.id for t in tasks]
        jobs = []
        for offset in range(0, len(ids), 150):
            batch = ids[offset : offset + 150]

            async def extract(batch=batch):
                with self.factory() as db:
                    tasks = list(db.scalars(k.scoped_tasks().where(k.Task.id.in_(batch))))
                    versions = {t.id: t.updated_at for t in tasks}
                    prompt = p.EXTRACT_PROMPT.format(
                        vocab="、".join(e.name for e in k.entity_vocabulary(db)) or "（暂无）",
                        tasks=rows(db, tasks),
                    )
                result = await self.ask(prompt, p.EXTRACT_SCHEMA)
                if len(result["tasks"]) != len(versions) or {
                    v["id"] for v in result["tasks"]
                } != set(versions):
                    raise ValueError("抽取结果缺少任务或包含未知任务")
                with self.factory() as db:
                    k.apply_extraction(db, result, versions)
                    db.commit()

            jobs.append(extract)
        await self.batches("extract", jobs)
        if mode == "refresh" and not (resume and resume["stage"] in ("assign", "summarize")):
            self.progress("merge", 0, 1)
            with self.factory() as db:
                tasks = list(db.scalars(k.scoped_tasks()))
                by_id = {t.id: t for t in tasks}
                listing = []
                for entity in k.entity_vocabulary(db):
                    links = list(
                        db.scalars(
                            select(TaskEntity.task_id).where(
                                TaskEntity.entity_id == entity.id, TaskEntity.task_id.in_(by_id)
                            )
                        )
                    )
                    listing.append(
                        f"{entity.name}｜{entity.kind}｜{len(links)}｜"
                        + " / ".join(by_id[id].title for id in links[:3])
                    )
                low, high = p.topic_range(len(tasks))
                prompt = p.MERGE_PROMPT.format(
                    n=len(tasks), low=low, high=high, entities="\n".join(listing)
                )
            if listing:
                result = await self.ask(prompt, p.MERGE_SCHEMA, "high")
                with self.factory() as db:
                    k.apply_merge(db, result)
                    db.commit()
            self.progress("merge", 1, 1)
        with self.factory() as db:
            visible_entities = {e.id for e in k.entity_vocabulary(db)}
            topic_ids = [
                t.id
                for t in db.scalars(select(Topic).where(Topic.archived_at.is_(None)))
                if k.defining(db, t.id) & visible_entities or k.members(db, t.id)
            ]
        jobs = []
        for topic_id in topic_ids:
            with self.factory() as db:
                candidates = [t.id for t in k.recall(db, topic_id)]
            for offset in range(0, len(candidates), 120):
                batch = candidates[offset : offset + 120]

                async def verify(topic_id=topic_id, batch=batch):
                    with self.factory() as db:
                        topic = db.get(Topic, topic_id)
                        tasks = list(db.scalars(k.scoped_tasks().where(k.Task.id.in_(batch))))
                        versions = {t.id: t.updated_at for t in tasks}
                        prompt = p.VERIFY_PROMPT.format(
                            name=topic.name,
                            description=topic.description,
                            summary=topic.summary,
                            tasks=rows(db, tasks),
                        )
                    result = await self.ask(prompt, p.VERIFY_SCHEMA)
                    if len(result["tasks"]) != len(versions) or {
                        v["id"] for v in result["tasks"]
                    } != set(versions):
                        raise ValueError("核验结果缺少任务或包含未知任务")
                    with self.factory() as db:
                        k.apply_verification(db, topic_id, result, versions)
                        db.commit()

                jobs.append(verify)
        await self.batches("assign", jobs)
        with self.factory() as db:
            changed = [
                t.id
                for t in db.scalars(select(Topic))
                if k.members(db, t.id)
                and (
                    not t.summarized_at
                    or (t.membership_changed_at and t.membership_changed_at > t.summarized_at)
                )
            ]
        if mode == "refresh":
            jobs = []
            for topic_id in changed:

                async def story(topic_id=topic_id):
                    with self.factory() as db:
                        topic = db.get(Topic, topic_id)
                        prompt = p.STORY_PROMPT.format(
                            name=topic.name,
                            description=topic.description,
                            tasks=rows(db, k.members(db, topic_id)[-STORY_TASKS:]),
                        )
                        version = topic.membership_changed_at
                        task_versions = {t.id: t.updated_at for t in k.members(db, topic_id)}
                    result = await self.ask(prompt, p.STORY_SCHEMA)
                    with self.factory() as db:
                        topic = db.get(Topic, topic_id)
                        if topic.membership_changed_at != version or task_versions != {
                            t.id: t.updated_at for t in k.members(db, topic_id)
                        }:
                            return
                        markdown = k.apply_story(db, topic_id, result)
                        folder = self.cwd / "wiki"
                        folder.mkdir(exist_ok=True)
                        (folder / f"{safe_name(topic.name)}-{topic.id}.md").write_text(
                            markdown, encoding="utf-8"
                        )
                        db.commit()

                jobs.append(story)
            await self.batches("summarize", jobs)
        with self.factory() as db:
            k.archive_empty(db)
            db.commit()
            counts = k.status(db)
            started = db.get(AgentRun, self.id).created_at
            processed = len(
                list(db.scalars(k.scoped_tasks().where(k.Task.knowledge_at >= started)))
            )
            changed_count = len(
                list(db.scalars(select(Topic.id).where(Topic.membership_changed_at >= started)))
            )
        return dict(
            summary=f"处理 {processed} 条任务，当前 {counts.topics} 个主题",
            tasks_processed=processed,
            entities=counts.entities,
            topics=counts.topics,
            changed_topics=changed_count,
        )

    async def report(self, kind, occurrence):
        start = date.fromisoformat(occurrence)
        with self.factory() as db:
            prompt = report_prompt(db, kind, start)
        result = await self.ask(prompt, p.REPORT_SCHEMA, "high", p.REPORT_INSTRUCTIONS)
        self.check()
        with self.factory() as db:
            row = db.scalar(select(Report).where(Report.run_id == self.id))
            if row is None:
                row = Report(kind=kind, start=start, markdown=result["markdown"], run_id=self.id)
                db.add(row)
                db.flush()
            folder = self.cwd / "reports"
            folder.mkdir(exist_ok=True)
            year, week, _ = start.isocalendar()
            label = "回顾" if kind == "personal" else "工作"
            (folder / f"{year}-W{week:02d}-{label}.md").write_text(row.markdown, encoding="utf-8")
            db.commit()
            return dict(summary=result["summary"], report_id=row.id)


def report_prompt(db, kind, start):
    scopes = ("work",) if kind == "work" else ("work", "personal")
    settings = db.get(Settings, 1)
    zone = ZoneInfo(settings.timezone)
    data = review.build(db, start, start + timedelta(days=7), scopes=scopes).model_dump(mode="json")
    for day in data["days"]:
        for item in [*day["items"], *day["focus"], *day["runs"]]:
            item["topics"] = k.topic_refs(db, item["task_id"])
    upcoming = []
    for task in db.scalars(k.scoped_tasks(scopes).where(k.Task.status == "open")):
        due = (
            task.due_date
            if task.is_all_day
            else task.due_at.astimezone(zone).date()
            if task.due_at
            else None
        )
        if due and start + timedelta(days=7) <= due < start + timedelta(days=14):
            upcoming.append(
                dict(
                    id=task.id,
                    title=task.title,
                    due=due.isoformat(),
                    topics=k.topic_refs(db, task.id),
                )
            )
    previous = db.scalar(
        select(Report)
        .where(Report.kind == kind, Report.start < start)
        .order_by(Report.start.desc(), Report.created_at.desc())
        .limit(1)
    )
    template = getattr(settings, f"report_template_{kind}")
    return json.dumps(
        dict(
            template=template if template is not None else p.REPORT_TEMPLATES[kind],
            review=data,
            next_week=upcoming,
            previous=previous.markdown if previous else None,
        ),
        ensure_ascii=False,
    )
