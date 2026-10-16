import asyncio
import json
import logging
import time
from contextlib import suppress
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.core.config import config
from app.core.db import make_engine
from app.core.types import utcnow
from app.models import AgentRun, Conversation, Settings, Tag, Task, TaskList
from app.runner.codex_adapter import CodexAdapter, TurnOutcome
from app.runner.prompts import (
    CHAT_INSTRUCTIONS,
    REFINE_INSTRUCTIONS,
    REFINE_SCHEMA,
    chat_prompt,
    refine_prompt,
    task_brief,
)
from app.runner.workspace import ensure_home
from app.schemas.agent import ChatAction, ChatResult, KnowledgeResult, RefineOutput, ReportResult
from app.services import bark, drive, knowledge
from app.services.agent import apply_refine, runtime

logger = logging.getLogger(__name__)


class Runner:
    def __init__(self, session_factory, config, adapter=None):
        self.factory, self.config = session_factory, config
        self.adapter = adapter if adapter is not None else CodexAdapter(config)
        self.home = config.data_dir / "agent"
        # Background runs and chat runs fill separate slots (§9.12).
        self.active = {}
        self.chats = {}
        self.login = None
        self.checked_at = 0

    async def start(self):
        with self.factory() as db:
            for run in db.scalars(select(AgentRun).where(AgentRun.status == "running")):
                run.status, run.error, run.finished_at = "failed", "runner 重启", utcnow()
            row = runtime(db)
            if row.login_state == "waiting_user":
                row.login_state, row.login_error = "failed", "runner 重启"
                row.login_url = row.login_code = None
            db.commit()
        self.home = await asyncio.to_thread(ensure_home, self.config.data_dir)
        await self.adapter.start()
        await self.check_auth()

    async def close(self):
        pending = [
            *self.active.values(),
            *self.chats.values(),
            *([self.login] if self.login else []),
        ]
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

    def claim(self, chat=False):
        with self.factory() as db:
            if runtime(db).auth_state != "ok":
                db.commit()
                return None
            ids = list(
                db.scalars(
                    select(AgentRun.id)
                    .where(
                        AgentRun.status == "queued",
                        (AgentRun.kind == "chat") if chat else (AgentRun.kind != "chat"),
                    )
                    .order_by(AgentRun.created_at, AgentRun.id)
                )
            )
            for id in ids:
                changed = db.execute(
                    update(AgentRun)
                    .where(AgentRun.id == id, AgentRun.status == "queued")
                    .values(status="running", started_at=utcnow(), finished_at=None)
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
        for task in [*self.active.values(), *self.chats.values()]:
            if task.done() and not task.cancelled() and (error := task.exception()):
                logger.error("Agent run could not save its outcome", exc_info=error)
        self.active = {id: task for id, task in self.active.items() if not task.done()}
        self.chats = {id: task for id, task in self.chats.items() if not task.done()}
        if self.login and self.login.done():
            self.login = None
        if requested and self.login is None:
            self.login = asyncio.create_task(self.device_login())
        if self.login is None and time.monotonic() - self.checked_at >= 300:
            await self.check_auth()
        if self.login is None:
            for pool, limit, chat in (
                (self.active, self.config.agent_concurrency, False),
                (self.chats, self.config.chat_concurrency, True),
            ):
                for _ in range(limit - len(pool)):
                    id = self.claim(chat)
                    if id is None:
                        break
                    pool[id] = asyncio.create_task(self.execute(id))

    def prepare(self, id):
        """Build a refine run's prompt; returns the task id and the prompt."""
        with self.factory() as db:
            run = db.get(AgentRun, id)
            task = db.get(Task, run.task_id)
            if task.deleted_at:
                raise ValueError("任务已删除")
            zone = db.get(Settings, 1).timezone
            run.prompt = refine_prompt(
                task,
                now_local=utcnow().astimezone(ZoneInfo(zone)),
                timezone=zone,
                list_name=db.get(TaskList, task.list_id).name,
                task_tags=[tag.name for tag in task.tags],
                drive_root=str((self.config.data_dir / "drive").resolve()),
                attachments=drive.attachment_paths(db, task.id, self.config),
                subtasks=[
                    (child.title, child.status == "done")
                    for child in db.scalars(
                        select(Task)
                        .where(Task.parent_id == task.id, Task.deleted_at.is_(None))
                        .order_by(Task.sort_key, Task.id)
                    )
                ],
                all_tags=list(db.scalars(select(Tag.name).order_by(Tag.sort_key))),
                all_lists=list(
                    db.scalars(
                        select(TaskList.name)
                        .where(TaskList.deleted_at.is_(None), TaskList.archived_at.is_(None))
                        .order_by(TaskList.sort_key)
                    )
                ),
            )
            run.prompt += knowledge.context(db, task.id)
            db.commit()
            return task.id, run.prompt

    def cancelled(self, id):
        with self.factory() as db:
            run = db.get(AgentRun, id)
            return run is None or run.cancel_requested

    async def execute(self, id):
        with self.factory() as db:
            kind = db.get(AgentRun, id).kind
        if kind in ("knowledge", "report"):
            await self.execute_library(id)
            return
        if kind == "chat":
            await self.execute_chat(id)
            return
        interrupted = False
        try:
            task_id, prompt = self.prepare(id)
            cwd = self.home / "tasks" / task_id
            cwd.mkdir(parents=True, exist_ok=True)
            path = self.config.data_dir / "runs" / f"{id}.jsonl"
            with path.open("a", encoding="utf-8") as file:

                def event(data):
                    # Token deltas are hundreds of lines per run and nothing reads them.
                    if is_delta(data["method"]):
                        return
                    file.write(json.dumps(data, ensure_ascii=False) + "\n")
                    file.flush()

                outcome = await asyncio.wait_for(
                    self.adapter.run_turn(
                        cwd=cwd,
                        instructions=REFINE_INSTRUCTIONS,
                        prompt=prompt,
                        schema=REFINE_SCHEMA,
                        on_event=event,
                        should_cancel=lambda: self.cancelled(id),
                    ),
                    self.config.agent_turn_timeout,
                )
        except TimeoutError:
            outcome = TurnOutcome(None, "failed", error="超时")
        except asyncio.CancelledError:
            interrupted = True
            outcome = TurnOutcome(None, "interrupted")
        except Exception as exc:
            logger.exception("Agent run %s failed", id)
            outcome = TurnOutcome(None, "failed", error=str(exc))
        await self.finish(id, outcome)
        if interrupted:
            raise asyncio.CancelledError

    def prepare_chat(self, id):
        """A chat message's prompt, the prompt to use if its thread is lost, and the thread."""
        with self.factory() as db:
            run = db.get(AgentRun, id)
            conversation = db.get(Conversation, run.conversation_id)
            zone = db.get(Settings, 1).timezone
            context = dict(now_local=utcnow().astimezone(ZoneInfo(zone)), timezone=zone)
            earlier = list(
                db.scalars(
                    select(AgentRun)
                    .where(
                        AgentRun.conversation_id == conversation.id,
                        AgentRun.id != run.id,
                        AgentRun.status == "succeeded",
                    )
                    .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
                    .limit(6)
                )
            )
            history = [(r.message, r.result["text"][:1500]) for r in reversed(earlier)]
            task_lines = None
            if conversation.task_id and not earlier:
                with suppress(HTTPException):
                    task = knowledge.visible_task(db, conversation.task_id)
                    task_lines = task_brief(
                        task,
                        list_name=db.get(TaskList, task.list_id).name,
                        task_tags=[tag.name for tag in task.tags],
                        attachments=drive.attachment_paths(db, task.id, self.config),
                    )
            run.prompt = chat_prompt(run.message, task_lines=task_lines, **context)
            restart = chat_prompt(run.message, history=history, **context)
            db.commit()
            return run.prompt, restart, conversation.thread_id

    async def execute_chat(self, id):
        interrupted, actions = False, []
        try:
            prompt, restart, thread_id = self.prepare_chat(id)
            cwd = self.home / "chat"
            cwd.mkdir(parents=True, exist_ok=True)
            path = self.config.data_dir / "runs" / f"{id}.jsonl"
            with path.open("a", encoding="utf-8") as file:

                def event(data):
                    # The reply streams to the page; other deltas are noise.
                    method = data["method"]
                    if is_delta(method) and method != "item/agentMessage/delta":
                        return
                    if method == "item/completed":
                        action = chat_action(data["payload"].get("item") or {})
                        if action:
                            actions.append(action)
                    file.write(json.dumps(data, ensure_ascii=False) + "\n")
                    file.flush()

                outcome = await asyncio.wait_for(
                    self.adapter.run_turn(
                        cwd=cwd,
                        instructions=CHAT_INSTRUCTIONS.format(
                            drive_root=(self.config.data_dir / "drive").resolve()
                        ),
                        prompt=prompt,
                        schema=None,
                        on_event=event,
                        should_cancel=lambda: self.cancelled(id),
                        thread_id=thread_id,
                        restart_prompt=restart,
                    ),
                    self.config.agent_turn_timeout,
                )
        except TimeoutError:
            outcome = TurnOutcome(None, "failed", error="超时")
        except asyncio.CancelledError:
            interrupted = True
            outcome = TurnOutcome(None, "interrupted")
        except Exception as exc:
            logger.exception("Chat run %s failed", id)
            outcome = TurnOutcome(None, "failed", error=str(exc))
        await self.finish(id, outcome, actions)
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
                    if not is_delta(data["method"]):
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

    async def finish(self, id, outcome, actions=()):
        result = None
        with self.factory() as db:
            run = db.get(AgentRun, id)
            if run is None or run.status != "running":
                return
            kind = run.kind
            if kind == "chat":
                text = outcome.final_text.strip()
                if outcome.status == "completed" and not text:
                    outcome.status, outcome.error = "failed", "没有回复"
                # A cut-off turn keeps its partial reply and what it already did to the tasks.
                if text or actions:
                    result = ChatResult(text=text, actions=list(actions))
                conversation = db.get(Conversation, run.conversation_id)
                if outcome.thread_id:
                    conversation.thread_id = outcome.thread_id
                conversation.updated_at = utcnow()
            elif outcome.status == "completed":
                try:
                    schema = {
                        "refine": RefineOutput,
                        "knowledge": KnowledgeResult,
                        "report": ReportResult,
                    }[kind]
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
            run.finished_at = utcnow()
            if run.cancel_requested or outcome.status == "interrupted":
                run.status = "cancelled"
            elif outcome.status == "unauthorized":
                run.status, run.error, run.finished_at = "waiting_auth", outcome.error, None
            elif kind == "chat" and outcome.status != "completed":
                run.status, run.error = "failed", outcome.error or "回复失败"
            elif result is not None:
                run.status, run.result, run.error = (
                    "succeeded",
                    result.model_dump(mode="json"),
                    None,
                )
            else:
                run.status, run.error = (
                    "failed",
                    outcome.error or ("完善失败" if kind == "refine" else "运行失败"),
                )
            if kind == "chat" and result is not None:
                run.result = result.model_dump(mode="json")
            status, message = run.status, run.message
            db.commit()
        # Refine results show on the task the user asked about; no push for them.
        if status == "waiting_auth":
            await self.set_auth("waiting_auth")
        elif status == "succeeded" and kind == "knowledge" and message == "refresh":
            await self.notify("总览已更新", result.summary, "/overview")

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


def is_delta(method):
    """Streaming increments: `item/agentMessage/delta`, `item/reasoning/textDelta`, …"""
    return method.lower().endswith("delta")


def chat_action(item):
    """A task the chat created or changed, from a finished todo MCP call."""
    if item.get("type") != "mcpToolCall" or item.get("tool") not in ("create_task", "update_task"):
        return None
    if item.get("server") != "todo":
        return None
    task_id = title = None
    for part in (item.get("result") or {}).get("content") or []:
        with suppress(ValueError, TypeError):
            task = json.loads(part.get("text") or "")
            task_id, title = task.get("id"), task.get("title")
            break
    error = item.get("error")
    return ChatAction(
        tool=item["tool"],
        task_id=task_id,
        title=title,
        error=(error.get("message") if isinstance(error, dict) else error) if error else None,
    )
