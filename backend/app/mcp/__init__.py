from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from sqlalchemy import and_, or_, select

from app.core.config import config
from app.models import Section, Settings, Task, TaskCompletion, TaskList
from app.services import drive, knowledge, review, tasks


class TodoTools:
    def __init__(self, session_factory, app_config=None):
        self.factory = session_factory
        self.config = app_config

    def compact(self, db, task):
        section = db.get(Section, task.section_id) if task.section_id else None
        due = task.due_date if task.is_all_day else task.due_at
        return {
            "id": task.id,
            "title": task.title,
            "list": db.get(TaskList, task.list_id).name,
            "section": section.name if section else None,
            "status": task.status,
            "priority": task.priority,
            "due": due.isoformat() if due else None,
            "tags": [tag.name for tag in task.tags],
            "parent_id": task.parent_id,
        }

    def full(self, db, task):
        return {
            **tasks.serialize(db, [task])[0].model_dump(mode="json"),
            **self.compact(db, task),
            "attachments": drive.attachment_paths(db, task.id, self.config),
            "subtasks": [
                {"id": child.id, "title": child.title, "status": child.status}
                for child in db.scalars(
                    select(Task)
                    .where(Task.parent_id == task.id, Task.deleted_at.is_(None))
                    .order_by(Task.sort_key, Task.id)
                )
            ],
        }

    def search_tasks(
        self,
        query: str = "",
        include_done: bool = False,
        limit: int = 20,
        status: str | None = None,
        completed_start: str | None = None,
        completed_end: str | None = None,
        list_name: str | None = None,
    ) -> list[dict]:
        """Search non-deleted tasks by title or content (case-insensitive). Returns compact tasks
        with list, section, status, priority, due date, tags and parent. By default only open tasks
        are included; use include_done to also search completed and won't-do tasks.
        """
        with self.factory() as db:
            stmt = (
                select(Task)
                .join(TaskList)
                .where(
                    Task.deleted_at.is_(None),
                    TaskList.deleted_at.is_(None),
                    TaskList.knowledge_scope != "excluded",
                )
            )
            if query:
                stmt = stmt.where(
                    or_(
                        Task.title.icontains(query, autoescape=True),
                        Task.content.icontains(query, autoescape=True),
                    )
                )
            if list_name is not None:
                stmt = stmt.where(TaskList.name == list_name)
            if status is not None:
                if status not in ("open", "done", "wont_do"):
                    raise ValueError("任务状态无效")
                stmt = stmt.where(Task.status == status)
            if completed_start or completed_end:
                zone = ZoneInfo(db.get(Settings, 1).timezone)
                conditions, repeats = [], []
                for value, lower in ((completed_start, True), (completed_end, False)):
                    if value:
                        at = datetime.combine(date.fromisoformat(value), time(), zone).astimezone(
                            UTC
                        )
                        conditions.append(
                            Task.completed_at >= at if lower else Task.completed_at < at
                        )
                        repeats.append(
                            TaskCompletion.completed_at >= at
                            if lower
                            else TaskCompletion.completed_at < at
                        )
                stmt = stmt.where(
                    or_(
                        (Task.status.in_(("done", "wont_do"))) & and_(*conditions),
                        Task.id.in_(select(TaskCompletion.task_id).where(*repeats)),
                    )
                )
            if not include_done and status is None and not (completed_start or completed_end):
                stmt = stmt.where(Task.status == "open")
            return [
                self.compact(db, task)
                for task in db.scalars(
                    stmt.order_by(Task.updated_at.desc(), Task.id.desc()).limit(
                        max(1, min(limit, 200))
                    )
                )
            ]

    def get_task(self, task_id: str) -> dict:
        """Read a task's full details, including Markdown content, tags, list name and subtasks.
        Deleted tasks are unavailable.
        """
        with self.factory() as db:
            return self.full(db, knowledge.visible_task(db, task_id))

    def review(self, start: str, end: str) -> dict:
        """Read local-day review data; end is exclusive. Excluded lists are invisible."""
        with self.factory() as db:
            return review.build(
                db, date.fromisoformat(start), date.fromisoformat(end), scopes=("work", "personal")
            ).model_dump(mode="json")

    def list_topics(self) -> list[dict]:
        """List active topics with visible members."""
        with self.factory() as db:
            return [
                dict(id=t.id, name=t.name, description=t.description, status=t.status)
                for t in knowledge.visible_topics(db)
            ]

    def get_topic(self, id: str) -> dict:
        """Read a topic, its timeline, tasks and neighbors."""
        with self.factory() as db:
            return knowledge.detail(db, id).model_dump(mode="json")


def create_mcp(session_factory, app_config=config):
    # Read-only: agents look tasks up for context; what they suggest is written by the runner.
    mcp = MCPServer("todo", instructions="Personal todo tools. Read tasks to understand context.")
    tools = TodoTools(session_factory, app_config)
    for name in (
        "search_tasks",
        "get_task",
        "review",
        "list_topics",
        "get_topic",
    ):
        mcp.tool()(getattr(tools, name))
    return mcp
