"""Import a Dida / TickTick backup CSV.

The export is a few preamble lines, then a header and one row per task. Folders, lists, kanban
columns (→ sections) and tags are matched by name and created when missing. Tasks already here
are skipped, so importing a backup twice is harmless. They're matched by title and creation time,
counting copies: a repeating task leaves one identical row per completed occurrence.
Attachments live on Dida's servers and aren't in the export: only their names are kept.
"""

import csv
import io
import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from urllib.parse import unquote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from fractional_indexing import generate_key_between
from sqlalchemy import func, select

from app.core.ids import new_id
from app.core.types import utcnow
from app.models import Folder, Reminder, Section, Settings, Tag, Task, TaskList
from app.schemas.imports import DidaImportResult, ImportedList
from app.services import recurrence
from app.services.ordering import container, key_for
from app.services.reminders import anchor
from app.services.tasks import inbox

REQUIRED = {"Folder Name", "List Name", "Title", "Status", "Created Time", "taskId", "parentId"}
STATUS = {"0": "open", "2": "done", "-1": "wont_do"}
PRIORITY = {"1": 1, "3": 3, "5": 5}
INBOX_NAMES = {"", "Inbox", "收集箱"}
ATTACHMENT = re.compile(r"!\[(file|image)\]\(([^)\s]+)\)")
TRIGGER = re.compile(r"(-)?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")
MAX_TITLE = 500


def read(text):
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff")))
    header = next((row for row in reader if row[:1] == ["Folder Name"]), None)
    if header is None or not set(header) >= REQUIRED:
        raise HTTPException(422, "这不是嘀嗒清单 / TickTick 导出的备份 CSV")
    return [dict(zip(header, row, strict=False)) for row in reader if any(row)]


def stamp(value):
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def order(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def zone_of(row, fallback):
    try:
        return ZoneInfo(row.get("Timezone") or fallback)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(fallback)


def attachment(match):
    icon = "🖼" if match[1] == "image" else "📎"
    return f"{icon} {unquote(match[2].rsplit('/', 1)[-1])}"


def text(row):
    """Title and notes. Attachment links become names, checklist marks become GFM task items,
    and a pasted-in essay of a title moves into the notes."""
    title = re.sub(r"\s*\n\s*", " ", row["Title"]).strip() or "无标题"
    content, attachments = ATTACHMENT.subn(attachment, row.get("Content", ""))
    content = re.sub(r"^▫", "- [ ] ", content, flags=re.M)
    content = re.sub(r"^▪", "- [x] ", content, flags=re.M).strip()
    if len(title) > MAX_TITLE:
        content = f"{title}\n\n{content}".strip()
        title = f"{title[:100]}…"
    return title, content, attachments


def schedule(row, zone):
    start, due = stamp(row.get("Start Date")), stamp(row.get("Due Date"))
    start, due = start or due, due or start
    if due is None:
        return {"is_all_day": True}
    start = min(start, due)
    flag = row.get("Is All Day")
    if flag == "true" or (flag != "false" and start.astimezone(zone).time() == time(0)):
        first, last = start.astimezone(zone).date(), due.astimezone(zone).date()
        if last > first:
            last -= timedelta(days=1)  # Dida's all-day ranges end at the midnight after
        return {"is_all_day": True, "start_date": first if first < last else None, "due_date": last}
    return {
        "is_all_day": False,
        "start_at": start if start < due else None,
        "due_at": due,
        "timezone": zone.key,
    }


def reminder_offsets(value, all_day):
    """Dida triggers are durations from the start (timed) or local midnight (all-day, e.g.
    P0DT9H0M0S); ours are minutes before the anchor, which is 09:00 for all-day tasks."""
    offsets, bad = [], 0
    for item in filter(None, re.split(r"[,\s]+", value.strip())):
        match = TRIGGER.fullmatch(item.removeprefix("TRIGGER:"))
        if not match:
            bad += 1
            continue
        sign, weeks, days, hours, minutes, _ = match.groups()
        after = ((int(weeks or 0) * 7 + int(days or 0)) * 24 + int(hours or 0)) * 60 + int(
            minutes or 0
        )
        after = -after if sign else after
        offsets.append(9 * 60 - after if all_day else -after)
    return list(dict.fromkeys(offsets)), bad


def repeat_rule(value):
    # Dida adds its own TT_* parts (skip holidays, workdays) that iCalendar doesn't know.
    parts = value.strip().removeprefix("RRULE:").split(";")
    return recurrence.normalize_rule(";".join(p for p in parts if p and not p.startswith("TT_")))


class Catalog:
    """Folders, lists, sections and tags by name, created on first use."""

    def __init__(self, db, rows):
        self.db = db
        self.inbox = inbox(db)
        self.lists, self.folders, self.tags = {}, {}, {}
        self.created_lists, self.new_sections, self.new_tags = set(), 0, []
        self.sections = {}
        self.columns = defaultdict(dict)
        self.view_modes = {}
        for row in rows:
            name = row["List Name"].strip()
            self.view_modes.setdefault(name, row.get("View Mode"))
            if row.get("Column Name"):
                self.columns[name].setdefault(row["Column Name"], order(row.get("Column Order")))

    def folder(self, name):
        if name not in self.folders:
            row = self.db.scalars(select(Folder).where(Folder.name == name)).first()
            if row is None:
                row = Folder(id=new_id(), name=name, sort_key=key_for(self.db, Folder, []))
                self.db.add(row)
                self.db.flush()
            self.folders[name] = row
        return self.folders[name]

    def list(self, row):
        name = row["List Name"].strip()
        if name not in self.lists:
            found = (
                self.inbox
                if name in INBOX_NAMES
                else self.db.scalars(
                    select(TaskList)
                    .where(TaskList.name == name, TaskList.deleted_at.is_(None))
                    .order_by(TaskList.archived_at.is_not(None))
                ).first()
            )
            if found is None:
                folder = row.get("Folder Name", "").strip()
                folder_id = self.folder(folder).id if folder else None
                found = TaskList(
                    id=new_id(),
                    name=name,
                    folder_id=folder_id,
                    view_mode="kanban" if self.view_modes.get(name) == "kanban" else "list",
                    sort_key=key_for(self.db, TaskList, container(TaskList, folder_id=folder_id)),
                )
                self.db.add(found)
                self.db.flush()
                self.created_lists.add(found.id)
            self.lists[name] = found
            self.add_sections(found, self.columns[name])
        return self.lists[name]

    def add_sections(self, task_list, columns):
        existing = {
            row.name: row
            for row in self.db.scalars(select(Section).where(Section.list_id == task_list.id))
        }
        for name in sorted(columns, key=columns.get):
            if name not in existing:
                existing[name] = Section(
                    id=new_id(),
                    list_id=task_list.id,
                    name=name,
                    sort_key=key_for(self.db, Section, container(Section, list_id=task_list.id)),
                )
                self.db.add(existing[name])
                self.db.flush()
                self.new_sections += 1
            self.sections[task_list.id, name] = existing[name]

    def tag(self, name):
        if name not in self.tags:
            row = self.db.scalars(select(Tag).where(Tag.name == name)).first()
            if row is None:
                row = Tag(id=new_id(), name=name, sort_key=key_for(self.db, Tag, []))
                self.db.add(row)
                self.db.flush()
                self.new_tags.append(name)
            self.tags[name] = row
        return self.tags[name]


def run(db, csv_text, dry_run=False):
    rows = read(csv_text)
    fallback_zone = db.get(Settings, 1).timezone
    now = utcnow()
    catalog = Catalog(db, rows)
    existing = defaultdict(list)
    for id, list_id, title, created in db.execute(
        select(Task.id, Task.list_id, Task.title, Task.created_at)
        .where(Task.deleted_at.is_(None))
        .order_by(Task.id)
    ):
        existing[title, created].append((id, list_id))
    ids = {}  # Dida taskId → (our id, list id), for new tasks and the duplicates they match
    placed = defaultdict(list)  # (list, section, parent) → [(Dida order, task)]
    counts = defaultdict(int)
    per_list = defaultdict(int)
    warnings = []
    bad_reminders, bad_repeats, orphans = 0, 0, 0

    # Parents before their subtasks; Dida exports one level of nesting.
    for row in sorted(rows, key=lambda row: bool(row.get("parentId"))):
        title, content, attachments = text(row)
        created = stamp(row.get("Created Time")) or now
        if existing[title, created]:
            ids[row["taskId"]] = existing[title, created].pop(0)
            counts["skipped"] += 1
            continue

        task_list = catalog.list(row)
        parent_id, list_id = ids.get(row.get("parentId") or "", (None, task_list.id))
        if row.get("parentId") and parent_id is None:
            orphans += 1
        section = None if parent_id else catalog.sections.get((list_id, row.get("Column Name")))
        status = STATUS.get(row["Status"], "open")
        zone = zone_of(row, fallback_zone)
        dates = schedule(row, zone)
        task = Task(
            id=new_id(),
            list_id=list_id,
            section_id=section.id if section else None,
            parent_id=parent_id,
            title=title,
            content=content,
            status=status,
            priority=PRIORITY.get(row.get("Priority"), 0),
            repeat_from="due",
            assignee="me",
            created_at=created,
            completed_at=None if status == "open" else stamp(row.get("Completed Time")) or created,
            deleted_at=None,
            **dates,
        )
        task.updated_at = task.completed_at or created
        task.tags = [
            catalog.tag(name)
            for name in dict.fromkeys(t.strip().lstrip("#") for t in row.get("Tags", "").split(","))
            if name
        ]
        dated = any(dates.get(key) for key in ("due_date", "due_at"))
        if dated and row.get("Repeat"):
            try:
                task.repeat_rule = repeat_rule(row["Repeat"])
                counts["repeats"] += 1
            except ValueError:
                bad_repeats += 1
        if dated and row.get("Reminder"):
            offsets, bad = reminder_offsets(row["Reminder"], task.is_all_day)
            bad_reminders += bad
            at = anchor(task, fallback_zone)
            for offset in offsets:
                fire = at - timedelta(minutes=offset)
                # Past reminders count as sent, or they would all go off right after the import.
                task.reminders.append(
                    Reminder(
                        offset_minutes=offset,
                        next_fire_at=fire if status == "open" and fire > now else None,
                        last_sent_at=now if fire <= now else None,
                    )
                )
                counts["reminders"] += 1

        ids[row["taskId"]] = (task.id, list_id)
        placed[task.list_id, task.section_id, parent_id].append((order(row.get("Order")), task))
        per_list[task.list_id] += 1
        counts["tasks"] += 1
        counts[status] += 1
        counts["subtasks"] += parent_id is not None
        counts["notes"] += row.get("Kind") == "NOTE"
        counts["attachments"] += attachments

    # Append each container's tasks after what's already there, in Dida's order.
    for (list_id, section_id, parent_id), items in placed.items():
        last = db.scalar(
            select(func.max(Task.sort_key)).where(
                *container(Task, list_id=list_id, section_id=section_id, parent_id=parent_id)
            )
        )
        for _, task in sorted(items, key=lambda item: item[0]):
            task.sort_key = last = generate_key_between(last, None)
    tasks = [task for items in placed.values() for _, task in items]
    new = {task.id for task in tasks}
    db.add_all(task for task in tasks if task.parent_id not in new)
    db.flush()
    db.add_all(task for task in tasks if task.parent_id in new)
    db.flush()

    if orphans:
        warnings.append(f"{orphans} 个子任务找不到父任务，已作为普通任务导入")
    if bad_repeats:
        warnings.append(f"{bad_repeats} 个重复规则无法识别，已去掉重复")
    if bad_reminders:
        warnings.append(f"{bad_reminders} 个提醒无法识别，已忽略")

    lists = [
        ImportedList(
            name="收集箱" if row.is_inbox else row.name,
            tasks=per_list[row.id],
            created=row.id in catalog.created_lists,
        )
        for row in dict.fromkeys(catalog.lists.values())
        if per_list[row.id] or row.id in catalog.created_lists
    ]
    result = DidaImportResult(
        dry_run=dry_run,
        tasks=counts["tasks"],
        skipped=counts["skipped"],
        open=counts["open"],
        done=counts["done"],
        wont_do=counts["wont_do"],
        subtasks=counts["subtasks"],
        notes=counts["notes"],
        lists=lists,
        new_sections=catalog.new_sections,
        new_tags=catalog.new_tags,
        reminders=counts["reminders"],
        repeats=counts["repeats"],
        attachments=counts["attachments"],
        warnings=warnings,
    )
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return result
