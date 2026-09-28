from datetime import date

from mcp.server.mcpserver import MCPServer
from sqlalchemy import or_, select

from app.core.config import config
from app.models import Section, Tag, Task, TaskList
from app.schemas.tasks import TaskCreate, TaskPatch
from app.services import drive, tasks
from app.services.ordering import key_for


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
        self, query: str = "", include_done: bool = False, limit: int = 20
    ) -> list[dict]:
        """Search non-deleted tasks by title or content (case-insensitive). Returns compact tasks
        with list, section, status, priority, due date, tags and parent. By default only open tasks
        are included; use include_done to also search completed and won't-do tasks.
        """
        with self.factory() as db:
            stmt = (
                select(Task)
                .join(TaskList)
                .where(Task.deleted_at.is_(None), TaskList.deleted_at.is_(None))
            )
            if query:
                stmt = stmt.where(
                    or_(
                        Task.title.icontains(query, autoescape=True),
                        Task.content.icontains(query, autoescape=True),
                    )
                )
            if not include_done:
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
            return self.full(db, tasks.get(db, Task, task_id))

    def create_task(
        self,
        title: str,
        content: str = "",
        list_id: str | None = None,
        parent_id: str | None = None,
        due_date: str | None = None,
        priority: int = 0,
    ) -> dict:
        """Create an open task assigned to the user (me). Omit list_id for the inbox, or supply
        parent_id to create a subtask in its parent's list. due_date uses YYYY-MM-DD;
        priority is 0 (none), 1 (low), 3 (medium), or 5 (high).
        """
        values = dict(title=title, content=content, priority=priority)
        for key, value in (("list_id", list_id), ("parent_id", parent_id), ("due_date", due_date)):
            if value is not None:
                values[key] = value
        with self.factory() as db:
            return self.full(db, tasks.create(db, TaskCreate(**values)))

    def update_task(
        self,
        task_id: str,
        title: str | None = None,
        content: str | None = None,
        priority: int | None = None,
        due_date: str | None = None,
        tag_names: list[str] | None = None,
    ) -> dict:
        """Update only title, content, priority, due date or tags. Cannot change status or delete.
        Omitted/null fields stay unchanged. due_date is YYYY-MM-DD (sets an all-day deadline).
        tag_names replaces all tags; unknown names are created and [] clears tags.
        """
        values = {
            key: value
            for key, value in (
                ("title", title),
                ("content", content),
                ("priority", priority),
            )
            if value is not None
        }
        if due_date is not None:
            values.update(due_date=date.fromisoformat(due_date), is_all_day=True)
        with self.factory() as db:
            tasks.get(db, Task, task_id)
            if tag_names is not None:
                ids = []
                for name in dict.fromkeys(tag_names):
                    if not name.strip():
                        raise ValueError("Tag name cannot be empty")
                    tag = db.scalar(select(Tag).where(Tag.name == name))
                    if tag is None:
                        tag = Tag(name=name, sort_key=key_for(db, Tag, []))
                        db.add(tag)
                        db.flush()
                    ids.append(tag.id)
                values["tag_ids"] = ids
            return self.full(db, tasks.update(db, task_id, TaskPatch(**values)))


def create_mcp(session_factory, app_config=config):
    mcp = MCPServer("todo", instructions="Personal todo tools. Read tasks to understand context.")
    tools = TodoTools(session_factory, app_config)
    for name in ("search_tasks", "get_task", "create_task", "update_task"):
        mcp.tool()(getattr(tools, name))
    return mcp
