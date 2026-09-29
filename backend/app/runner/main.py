import asyncio
import json
import logging
import re
import time
from contextlib import suppress
from zoneinfo import ZoneInfo

from openai_codex import Sandbox
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.core.config import config
from app.core.db import make_engine
from app.core.types import utcnow
from app.models import AgentRun, DriveFile, Settings, Tag, Task, TaskAttachment, TaskList
from app.runner.codex_adapter import CodexAdapter, TurnOutcome
from app.runner.prompts import (
    EXECUTE_SCHEMA,
    HANDOFF_INSTRUCTIONS,
    REFINE_INSTRUCTIONS,
    REFINE_SCHEMA,
    SCHEDULED_INSTRUCTIONS,
    execute_prompt,
    followup_prompt,
    handoff_markdown,
    refine_prompt,
    scheduled_prompt,
)
from app.runner.workspace import ensure_home, snapshot
from app.schemas.agent import ExecuteResult, KnowledgeResult, RefineOutput, ReportResult
from app.services import bark, drive, knowledge, recurrence
from app.services.agent import apply_refine, runtime

logger = logging.getLogger(__name__)


class Runner:
    def __init__(self, session_factory, config, adapter=None):
        self.factory, self.config = session_factory, config
        self.adapter = adapter if adapter is not None else CodexAdapter(config)
        self.home = config.data_dir / "agent"
        self.active = {}
        self.login = None
        self.checked_at = 0
        self.git_lock = asyncio.Lock()

    async def start(self):
        with self.factory() as db:
            for run in db.scalars(select(AgentRun).where(AgentRun.status == "running")):
                run.status, run.error, run.finished_at = "failed", "runner 重启", utcnow()
                if run.task_id and run.kind in ("execute", "followup", "scheduled"):
                    db.get(Task, run.task_id).agent_state = "awaiting_review"
            row = runtime(db)
            if row.login_state == "waiting_user":
                row.login_state, row.login_error = "failed", "runner 重启"
                row.login_url = row.login_code = None
            db.commit()
        async with self.git_lock:
            self.home = await asyncio.to_thread(ensure_home, self.config.data_dir)
        await self.adapter.start()
        await self.check_auth()

    async def close(self):
        pending = [*self.active.values(), *([self.login] if self.login else [])]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await self.adapter.close()

    async def notify(self, title, body, path):
        with self.factory() as db:
            settings = db.get(Settings, 1)
            url = settings.bark_url if settings else None
        if url:
            try:
                await asyncio.to_thread(
                    bark.send,
                    url,
                    title,
                    body,
                    self.config.public_base_url,
                    group="agent",
                    path=path,
                )
            except Exception:
                logger.exception("Bark agent notification failed")

    async def set_auth(self, state, email=None):
        alert = False
        with self.factory() as db:
            row = runtime(db)
            row.auth_state, row.account_email = state, email
            if state == "waiting_auth":
                db.execute(
                    update(AgentRun)
                    .where(AgentRun.status == "queued")
                    .values(status="waiting_auth")
                )
                if row.auth_alerted_at is None:
                    row.auth_alerted_at = utcnow()
                    alert = True
            elif state == "ok":
                row.auth_alerted_at = None
                db.execute(
                    update(AgentRun)
                    .where(AgentRun.status == "waiting_auth")
                    .values(status="queued", finished_at=None, error=None)
                )
            db.commit()
        if alert:
            await self.notify("Codex 登录失效", "打开设置重新登录", "/settings")

    async def check_auth(self):
        state, email = await self.adapter.account()
        await self.set_auth(state, email)
        self.checked_at = time.monotonic()

    async def device_login(self):
        handle = None
        try:
            # Re-check immediately before the destructive SDK login operation.
            state, email = await self.adapter.account()
            if state == "ok":
                await self.set_auth(state, email)
            else:
                handle = await self.adapter.start_device_login()
                with self.factory() as db:
                    row = runtime(db)
                    row.login_state = "waiting_user"
                    row.login_url, row.login_code = handle.verification_url, handle.user_code
                    db.commit()
                completed = await asyncio.wait_for(handle.wait(), 900)
                if not completed.success:
                    raise RuntimeError(completed.error or "登录失败")
                await self.check_auth()
                with self.factory() as db:
                    if runtime(db).auth_state != "ok":
                        raise RuntimeError("登录后账号不可用")
            with self.factory() as db:
                row = runtime(db)
                row.login_state, row.login_error = "succeeded", None
                row.login_url = row.login_code = None
                db.commit()
        except (Exception, asyncio.CancelledError) as exc:
            if handle:
                with suppress(Exception):
                    await handle.cancel()
            with self.factory() as db:
                row = runtime(db)
                row.login_state = "failed"
                row.login_error = (
                    "登录超时" if isinstance(exc, TimeoutError) else str(exc) or "登录取消"
                )
                row.login_url = row.login_code = None
                db.commit()
            if isinstance(exc, asyncio.CancelledError):
                raise
            logger.exception("Codex device login failed")

    def claim(self):
        with self.factory() as db:
            if runtime(db).auth_state != "ok":
                db.commit()
                return None
            ids = list(
                db.scalars(
                    select(AgentRun.id)
                    .where(AgentRun.status == "queued")
                    .order_by(AgentRun.created_at, AgentRun.id)
                )
            )
            for id in ids:
                changed = db.execute(
                    update(AgentRun)
                    .where(AgentRun.id == id, AgentRun.status == "queued")
                    .values(
                        status="running", started_at=utcnow(), finished_at=None, commit_after=None
                    )
                ).rowcount
                db.commit()
                if changed:
                    return id
            return None

    async def tick(self):
        with self.factory() as db:
            row = runtime(db)
            row.heartbeat_at = utcnow()
            requested = row.login_state == "requested"
            if row.auth_state == "waiting_auth":
                db.execute(
                    update(AgentRun)
                    .where(AgentRun.status == "queued")
                    .values(status="waiting_auth")
                )
            db.commit()
        for task in self.active.values():
            if task.done() and not task.cancelled() and (error := task.exception()):
                logger.error("Agent run could not save its outcome", exc_info=error)
        self.active = {id: task for id, task in self.active.items() if not task.done()}
        if self.login and self.login.done():
            self.login = None
        if requested and self.login is None:
            self.login = asyncio.create_task(self.device_login())
        if self.login is None and time.monotonic() - self.checked_at >= 300:
            await self.check_auth()
        if self.login is None:
            for _ in range(self.config.agent_concurrency - len(self.active)):
                id = self.claim()
                if id is None:
                    break
                self.active[id] = asyncio.create_task(self.execute(id))

    def prepare(self, id):
        with self.factory() as db:
            run = db.get(AgentRun, id)
            if run.task_id is None:
                return None, run.prompt, run.kind, None, None
            task = db.get(Task, run.task_id)
            if task.deleted_at:
                raise ValueError("任务已删除")
            zone = db.get(Settings, 1).timezone
            context = dict(
                now_local=utcnow().astimezone(ZoneInfo(zone)),
                timezone=zone,
                list_name=db.get(TaskList, task.list_id).name,
                task_tags=[tag.name for tag in task.tags],
                drive_root=str((self.config.data_dir / "drive").resolve()),
                attachments=drive.attachment_paths(db, task.id, self.config),
            )
            subtasks = [
                (child.title, child.status == "done")
                for child in db.scalars(
                    select(Task)
                    .where(Task.parent_id == task.id, Task.deleted_at.is_(None))
                    .order_by(Task.sort_key, Task.id)
                )
            ]
            if run.kind == "refine":
                run.prompt = refine_prompt(
                    task,
                    **context,
                    subtasks=subtasks,
                    all_tags=list(db.scalars(select(Tag.name).order_by(Tag.sort_key))),
                    all_lists=list(
                        db.scalars(
                            select(TaskList.name)
                            .where(TaskList.deleted_at.is_(None), TaskList.archived_at.is_(None))
                            .order_by(TaskList.sort_key)
                        )
                    ),
                )
            elif run.kind == "execute":
                handoff = handoff_markdown(task, **context, subtasks=subtasks, message=run.message)
                cwd = self.home / "tasks" / task.id
                cwd.mkdir(parents=True, exist_ok=True)
                (cwd / "HANDOFF.md").write_text(handoff + "\n", encoding="utf-8")
                run.prompt = execute_prompt(handoff)
            elif run.kind == "followup":
                run.prompt = followup_prompt(run.message)
            else:
                run.prompt = scheduled_prompt(task, **context, occurrence=run.occurrence)
            run.prompt += knowledge.context(db, task.id)
            db.commit()
            # A handoff starts a fresh thread in the task's project (or picks its own thread back
            # up after a re-login); a followup continues the task's thread.
            thread_id = {"followup": task.codex_thread_id, "execute": run.thread_id}.get(run.kind)
            return task.id, run.prompt, run.kind, thread_id, task.title

    def cancelled(self, id):
        with self.factory() as db:
            run = db.get(AgentRun, id)
            return run is None or run.cancel_requested

    async def save_snapshot(self, id, phase):
        cancelled = False
        try:
            async with self.git_lock:
                with self.factory() as db:
                    run = db.get(AgentRun, id)
                    if phase == "before" and run.commit_before:
                        return
                work = asyncio.create_task(
                    asyncio.to_thread(snapshot, self.home, f"run {id}: {phase}")
                )
                try:
                    commit = await asyncio.shield(work)
                except asyncio.CancelledError:
                    # A worker thread cannot be cancelled; retain the lock until git exits.
                    cancelled = True
                    commit = await work
                with self.factory() as db:
                    setattr(db.get(AgentRun, id), f"commit_{phase}", commit)
                    db.commit()
        except Exception:
            logger.exception("Agent run %s %s snapshot failed", id, phase)
        if cancelled:
            raise asyncio.CancelledError

    async def execute(self, id):
        with self.factory() as db:
            kind = db.get(AgentRun, id).kind
            writable = kind != "refine"
        if kind in ("knowledge", "report"):
            await self.execute_library(id)
            return
        interrupted = False
        try:
            task_id, prompt, kind, thread_id, title = self.prepare(id)
            cwd = self.home / "tasks" / task_id
            cwd.mkdir(parents=True, exist_ok=True)
            project_id = None
            if kind == "execute":
                project_id = await self.adapter.ensure_project(task_id, title, cwd)
            instructions, schema = {
                "refine": (REFINE_INSTRUCTIONS, REFINE_SCHEMA),
                "scheduled": (SCHEDULED_INSTRUCTIONS, EXECUTE_SCHEMA),
            }.get(kind, (HANDOFF_INSTRUCTIONS, None))
            if writable:
                await self.save_snapshot(id, "before")
            path = self.config.data_dir / "runs" / f"{id}.jsonl"
            with path.open("a", encoding="utf-8") as file:

                def event(data):
                    # Token deltas are hundreds of lines per run and nothing reads them.
                    if data["method"].endswith("/delta"):
                        return
                    file.write(json.dumps(data, ensure_ascii=False) + "\n")
                    file.flush()

                outcome = await asyncio.wait_for(
                    self.adapter.run_turn(
                        cwd=cwd,
                        instructions=instructions,
                        prompt=prompt,
                        schema=schema,
                        on_event=event,
                        should_cancel=lambda: self.cancelled(id),
                        thread_id=thread_id,
                        sandbox=Sandbox.workspace_write if writable else Sandbox.read_only,
                        effort="high" if writable else "medium",
                        project_id=project_id,
                    ),
                    self.config.agent_execute_timeout
                    if writable
                    else self.config.agent_turn_timeout,
                )
        except TimeoutError:
            outcome = TurnOutcome(None, "failed", error="超时")
        except asyncio.CancelledError:
            interrupted = True
            outcome = TurnOutcome(None, "interrupted")
        except Exception as exc:
            logger.exception("Agent run %s failed", id)
            outcome = TurnOutcome(None, "failed", error=str(exc))
        if writable:
            after = asyncio.create_task(self.save_snapshot(id, "after"))
            try:
                await asyncio.shield(after)
            except asyncio.CancelledError:
                interrupted = True
                outcome.status = "interrupted"
                await after
        await self.finish(id, outcome)
        if interrupted:
            raise asyncio.CancelledError

    async def execute_library(self, id):
        from app.runner.library import LibraryRun, TurnStopped

        interrupted = False
        try:
            path = self.config.data_dir / "runs" / f"{id}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as file:

                def event(data):
                    if not data["method"].endswith("/delta"):
                        file.write(json.dumps(data, ensure_ascii=False) + "\n")
                        file.flush()

                pipeline = LibraryRun(self, id, event)
                with self.factory() as db:
                    run = db.get(AgentRun, id)
                    kind, message, occurrence = run.kind, run.message, run.occurrence
                if kind == "knowledge":
                    result = KnowledgeResult.model_validate(await pipeline.knowledge(message))
                else:
                    result = ReportResult.model_validate(await pipeline.report(message, occurrence))
                outcome = TurnOutcome(None, "completed", result.model_dump_json())
        except TurnStopped as exc:
            outcome = exc.outcome
        except TimeoutError:
            outcome = TurnOutcome(None, "failed", error="超时")
        except asyncio.CancelledError:
            interrupted = True
            outcome = TurnOutcome(None, "interrupted")
        except Exception as exc:
            logger.exception("Library run %s failed", id)
            outcome = TurnOutcome(None, "failed", error=str(exc))
        await self.finish(id, outcome)
        if interrupted:
            raise asyncio.CancelledError

    def reply(self, db, run, text):
        """A hand-over reply is plain Markdown: its first line is the summary, and what the run
        handed back with `deliver` counts as done (§9.10)."""
        text = text.strip()
        if not text:
            return None
        first = next(line for line in text.splitlines() if line.strip())
        summary = re.sub(r"^[#>*\-\s\d.]+|\*\*|__", "", first).strip()[:120] or first[:120]
        delivered = list(
            db.scalars(
                select(DriveFile.path)
                .join(TaskAttachment, TaskAttachment.file_id == DriveFile.id)
                .where(
                    TaskAttachment.task_id == run.task_id,
                    TaskAttachment.created_at >= run.started_at,
                    DriveFile.deleted_at.is_(None),
                )
                .order_by(TaskAttachment.created_at, TaskAttachment.id)
            )
        )
        return ExecuteResult(
            summary=summary,
            outcome="done" if delivered else None,
            report=text,
            files=[],
            questions=[],
            next_steps=[],
            delivered=delivered,
        )

    def refine(self, db, task, output):
        previous = db.scalar(
            select(AgentRun.result)
            .where(
                AgentRun.task_id == task.id,
                AgentRun.kind == "refine",
                AgentRun.status == "succeeded",
            )
            .order_by(AgentRun.finished_at.desc(), AgentRun.id.desc())
            .limit(1)
        )
        block = ((previous or {}).get("applied") or {}).get("content_block")
        today = utcnow().astimezone(ZoneInfo(db.get(Settings, 1).timezone)).date()
        return apply_refine(db, task, output, block, today)

    def after_scheduled(self, db, task, run):
        """Finish this occurrence and move the series on, whatever the outcome (§9.2)."""
        now = utcnow()
        if not recurrence.complete(db, task, now):
            task.status, task.completed_at = "done", now

    async def finish(self, id, outcome):
        result = None
        with self.factory() as db:
            run = db.get(AgentRun, id)
            if run is None or run.status != "running":
                return
            kind = run.kind
            if outcome.status == "completed" and kind in ("execute", "followup"):
                result = self.reply(db, run, outcome.final_text)
                if result is None:
                    outcome.status, outcome.error = "failed", "没有回复"
            elif outcome.status == "completed":
                try:
                    schema = {
                        "refine": RefineOutput,
                        "knowledge": KnowledgeResult,
                        "report": ReportResult,
                    }.get(kind, ExecuteResult)
                    result = schema.model_validate_json(outcome.final_text)
                except ValueError:
                    outcome.status, outcome.error = "failed", "输出格式不符合要求"
            task = db.get(Task, run.task_id) if run.task_id else None
            if kind == "refine" and result is not None and not run.cancel_requested:
                try:
                    result = self.refine(db, task, result)
                except Exception:
                    logger.exception("Agent run %s could not update its task", id)
                    db.rollback()
                    result, outcome.error = None, "更新任务失败"
            run.thread_id = outcome.thread_id or run.thread_id
            if outcome.thread_id and task is not None:
                task.codex_thread_id = outcome.thread_id
            run.finished_at = utcnow()
            if run.cancel_requested or outcome.status == "interrupted":
                run.status = "cancelled"
            elif outcome.status == "unauthorized":
                run.status, run.error, run.finished_at = "waiting_auth", outcome.error, None
            elif result is not None:
                run.status, run.result, run.error = (
                    "succeeded",
                    result.model_dump(mode="json"),
                    None,
                )
            else:
                run.status, run.error = (
                    "failed",
                    outcome.error or ("完善失败" if kind == "refine" else "执行失败"),
                )
            if kind in ("execute", "followup"):
                task.agent_state = (
                    "executing" if run.status == "waiting_auth" else "awaiting_review"
                )
            elif kind == "scheduled":
                task.agent_state = None
                if run.status != "waiting_auth":
                    self.after_scheduled(db, task, run)
            status, title, task_id, error = (
                run.status,
                task.title if task else None,
                run.task_id,
                run.error,
            )
            message = run.message
            db.commit()
        if status == "waiting_auth":
            await self.set_auth("waiting_auth")
        elif kind in ("knowledge", "report"):
            if status == "succeeded" and kind == "knowledge" and message == "refresh":
                await self.notify("总览已更新", result.summary, "/overview")
        elif kind == "refine":
            pass  # The user asked for it and sees the result on the task; no push.
        elif status == "succeeded":
            label = (
                "执行完成"
                if kind == "scheduled"
                else "已交付"
                if result.delivered
                else "Agent 回复"
            )
            await self.notify(f"{label}：{title}", result.summary, f"/tasks/{task_id}")
        elif status == "failed":
            await self.notify(f"执行失败：{title}", error, f"/tasks/{task_id}")

    async def run(self):
        try:
            await self.start()
            while True:
                try:
                    await self.tick()
                except Exception:
                    logger.exception("Agent runner tick failed")
                await asyncio.sleep(2)
        finally:
            await self.close()


async def main():
    config.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(config.db_url)
    try:
        await Runner(sessionmaker(engine, expire_on_commit=False), config).run()
    finally:
        engine.dispose()
