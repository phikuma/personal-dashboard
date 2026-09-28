import mimetypes
import os
import shutil
import stat
from datetime import UTC, datetime, timedelta
from functools import wraps
from pathlib import Path
from threading import RLock

from anyio import from_thread
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.core.config import config
from app.core.types import utcnow
from app.models import DriveFile, Task, TaskAttachment, UploadSession
from app.schemas.drive import DriveEntry, DriveListing, TrashItem
from app.schemas.drive import UploadSession as UploadOut

CHUNK_SIZE = 10 * 1024 * 1024
_lock = RLock()


def locked(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with _lock:
            return function(*args, **kwargs)

    return wrapped


def data_dir(db):
    return Path(db.info.get("data_dir", config.data_dir))


def resolve(root, rel):
    """Resolve a relative path without following any symlinks."""
    if "\0" in rel or Path(rel).is_absolute():
        raise HTTPException(422, "路径必须是相对路径")
    parts = rel.split("/") if rel else []
    if any(part in ("", ".", "..") for part in parts):
        raise HTTPException(422, "路径包含无效部分")
    path = root
    if path.is_symlink():
        raise HTTPException(404, "文件不存在")
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise HTTPException(404, "文件不存在")
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(root.resolve()):
            raise HTTPException(422, "路径超出根目录")
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(422, "路径无效") from exc
    return resolved


def drive_path(db, rel):
    return resolve(data_dir(db) / "drive", rel)


def root_path(db, root, rel):
    if root == "agent" and ".git" in rel.split("/"):
        raise HTTPException(404, "文件不存在")
    return resolve(data_dir(db) / root, rel)


def valid_name(name):
    if (
        not name
        or "/" in name
        or "\0" in name
        or name in (".", "..")
        or len(name.encode("utf-8")) > 255
    ):
        raise HTTPException(422, "文件名无效或超过 255 字节")
    return name


def require(path, *, directory=False):
    if not path.exists():
        raise HTTPException(404, "文件不存在")
    if directory and not path.is_dir():
        raise HTTPException(400, "目标不是文件夹")
    if not path.is_dir() and not path.is_file():
        raise HTTPException(404, "文件不存在")
    return path


def mutable_path(db, rel):
    if not rel:
        raise HTTPException(400, "不能操作云盘根目录")
    return require(drive_path(db, rel))


def mime(path):
    if path.is_dir():
        return None
    return "text/markdown" if path.suffix.lower() == ".md" else mimetypes.guess_type(path.name)[0]


def metadata(path):
    info = path.stat(follow_symlinks=False)
    is_dir = stat.S_ISDIR(info.st_mode)
    return dict(
        is_dir=is_dir,
        size=None if is_dir else info.st_size,
        mime=mime(path),
        mtime=datetime.fromtimestamp(info.st_mtime, UTC),
        inode=info.st_ino,
    )


def entry(row):
    return DriveEntry(
        id=row.id,
        root="drive",
        name=Path(row.path).name,
        path=row.path,
        is_dir=row.is_dir,
        size=row.size,
        mime=row.mime,
        mtime=row.mtime,
    )


def children(db, root, rel):
    path = require(root_path(db, root, rel), directory=True)
    for child in path.iterdir():
        if child.is_symlink() or (root == "agent" and child.name == ".git"):
            continue
        if child.is_dir() or child.is_file():
            yield child.relative_to((data_dir(db) / root).resolve()).as_posix()


def live_rows(db):
    return select(DriveFile).where(DriveFile.deleted_at.is_(None))


def subtree(db, rel):
    return list(
        db.scalars(
            live_rows(db).where(
                (DriveFile.path == rel) | DriveFile.path.startswith(rel + "/", autoescape=True)
            )
        )
    )


def on_disk(db, rel):
    try:
        path = drive_path(db, rel)
        return path.is_file() or path.is_dir()
    except HTTPException:
        return False


def repath(db, row, rel):
    old = row.path
    for child in subtree(db, old):
        child.path = rel + child.path[len(old) :]
    row.path = rel
    db.flush()


def index_path(db, rel):
    path = require(drive_path(db, rel))
    values = metadata(path)
    row = db.scalar(live_rows(db).where(DriveFile.path == rel))
    if row is None:
        for candidate in db.scalars(live_rows(db).where(DriveFile.inode == values["inode"])):
            if not on_disk(db, candidate.path):
                row = candidate
                repath(db, row, rel)
                break
    if row is None:
        row = DriveFile(path=rel, **values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    db.flush()
    return row


@locked
def sync_dir(db, rel):
    for child in children(db, "drive", rel):
        index_path(db, child)


def index_tree(db, rel):
    row = index_path(db, rel) if rel else None
    if not rel or row.is_dir:
        for child in children(db, "drive", rel):
            index_tree(db, child)
    return row


@locked
def reconcile(db):
    index_tree(db, "")
    for row in list(db.scalars(live_rows(db))):
        if not on_disk(db, row.path):
            db.delete(row)
    db.commit()


@locked
def listing(db, root, rel):
    require(root_path(db, root, rel), directory=True)
    if root == "drive":
        sync_dir(db, rel)
        rows = {row.path: row for row in db.scalars(live_rows(db))}
        entries = [entry(rows[child]) for child in children(db, root, rel)]
        db.commit()
    else:
        entries = []
        for child in children(db, root, rel):
            values = metadata(root_path(db, root, child))
            values.pop("inode")
            entries.append(
                DriveEntry(id=None, root=root, name=Path(child).name, path=child, **values)
            )
    entries.sort(key=lambda item: (not item.is_dir, item.name.casefold(), item.name))
    return DriveListing(root=root, path=rel, entries=entries)


def get_file(db, id):
    row = db.get(DriveFile, id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(404, "文件不存在")
    require(drive_path(db, row.path))
    return row


@locked
def search(db, q, limit):
    rows = [
        row for row in db.scalars(live_rows(db)) if q.casefold() in Path(row.path).name.casefold()
    ]
    rows.sort(key=lambda row: (not row.is_dir, Path(row.path).name.casefold(), row.path))
    return [entry(row) for row in rows if on_disk(db, row.path)][:limit]


def occupied(path):
    return path.exists() or path.is_symlink()


def available(parent, name, is_dir):
    valid_name(name)
    candidate = parent / name
    suffix = "" if is_dir else Path(name).suffix
    stem = name[: -len(suffix)] if suffix else name
    n = 0
    while occupied(candidate):
        n += 1
        marker = f" ({n})"
        budget = 255 - len(marker.encode("utf-8"))
        extension = suffix.encode("utf-8")[: budget - len(stem[:1].encode("utf-8"))].decode(
            "utf-8", errors="ignore"
        )
        tail = marker + extension
        base = stem.encode("utf-8")[: 255 - len(tail.encode("utf-8"))].decode(
            "utf-8", errors="ignore"
        )
        candidate = parent / (base + tail)
    return candidate


def relative(db, path):
    return path.relative_to((data_dir(db) / "drive").resolve()).as_posix()


def reconcile_target(db, path):
    """Clear stale destination rows before moving another indexed tree into place."""
    if subtree(db, relative(db, path)):
        reconcile(db)


def ensure_parents(db, rel):
    path = drive_path(db, rel)
    names = rel.split("/") if rel else []
    for name in names:
        valid_name(name)
    current = ""
    for name in names:
        current = f"{current}/{name}" if current else name
        parent = drive_path(db, current)
        if parent.exists():
            require(parent, directory=True)
        else:
            parent.mkdir()
        index_path(db, current)
    return path


@locked
def mkdir(db, rel):
    if not rel:
        raise HTTPException(409, "文件夹已存在")
    path = drive_path(db, rel)
    valid_name(path.name)
    require(path.parent, directory=True)
    if occupied(path):
        raise HTTPException(409, "名称已存在")
    path.mkdir()
    row = index_path(db, rel)
    db.commit()
    return entry(row)


@locked
def rename(db, rel, name):
    path = mutable_path(db, rel)
    valid_name(name)
    target = path.with_name(name)
    if target != path and occupied(target):
        raise HTTPException(409, "名称已存在")
    row = index_tree(db, rel)
    if target != path:
        reconcile_target(db, target)
        path.rename(target)
        repath(db, row, relative(db, target))
        index_path(db, row.path)
    db.commit()
    return entry(row)


def selected(db, paths):
    items = [(rel, mutable_path(db, rel)) for rel in dict.fromkeys(paths)]
    return items


@locked
def move(db, paths, to):
    destination = require(drive_path(db, to), directory=True)
    items = selected(db, paths)
    conflicts, names = set(), set()
    for _rel, path in items:
        if path.is_dir() and destination.is_relative_to(path):
            raise HTTPException(400, "不能把文件夹移动到自身或子文件夹")
        if any(path != other and path.is_relative_to(other) for _, other in items):
            raise HTTPException(400, "不能同时移动文件夹及其子项")
        if path.name in names or (path.parent != destination and occupied(destination / path.name)):
            conflicts.add(path.name)
        names.add(path.name)
    if conflicts:
        raise HTTPException(409, "名称冲突：" + "、".join(sorted(conflicts)))
    result = []
    for rel, path in items:
        row = index_tree(db, rel)
        if path.parent != destination:
            target = destination / path.name
            reconcile_target(db, target)
            path.rename(target)
            repath(db, row, relative(db, target))
            index_path(db, row.path)
        result.append(entry(row))
    db.commit()
    return result


@locked
def trash(db, paths):
    items = selected(db, paths)
    items = [
        (rel, path)
        for rel, path in items
        if not any(path != other and path.is_relative_to(other) for _, other in items)
    ]
    stamp = utcnow()
    for rel, path in items:
        row = index_tree(db, rel)
        target = resolve(data_dir(db) / "trash", row.id)
        target.mkdir()
        path.rename(target / path.name)
        for child in subtree(db, rel):
            child.deleted_at, child.trash_key = stamp, row.id
    db.commit()


def trash_row(db, id):
    row = db.get(DriveFile, id)
    if row is None or row.deleted_at is None or row.trash_key != row.id:
        raise HTTPException(404, "回收站项目不存在")
    return row


@locked
def trash_listing(db):
    rows = list(db.scalars(select(DriveFile).where(DriveFile.deleted_at.is_not(None))))
    sizes = {}
    for row in rows:
        sizes[row.trash_key] = sizes.get(row.trash_key, 0) + (row.size or 0)
    return [
        TrashItem(
            id=row.id,
            name=Path(row.path).name,
            path=row.path,
            is_dir=row.is_dir,
            size=sizes[row.id] if row.is_dir else row.size,
            deleted_at=row.deleted_at,
        )
        for row in sorted(rows, key=lambda row: (row.deleted_at, row.id), reverse=True)
        if row.trash_key == row.id
    ]


@locked
def restore(db, id):
    row = trash_row(db, id)
    old = row.path
    source = require(resolve(data_dir(db) / "trash", f"{id}/{Path(old).name}"))
    parent = ensure_parents(db, old.rpartition("/")[0])
    target = available(parent, Path(old).name, row.is_dir)
    reconcile_target(db, target)
    source.rename(target)
    resolve(data_dir(db) / "trash", id).rmdir()
    rel = relative(db, target)
    for child in db.scalars(select(DriveFile).where(DriveFile.trash_key == id)):
        child.path = rel + child.path[len(old) :]
        child.deleted_at = child.trash_key = None
    db.flush()
    index_tree(db, rel)
    db.commit()
    return entry(row)


def remove_trash(db, id):
    path = resolve(data_dir(db) / "trash", id)
    if path.exists():
        shutil.rmtree(path)
    db.execute(delete(DriveFile).where(DriveFile.trash_key == id))


@locked
def purge(db, id=None):
    if id is not None:
        trash_row(db, id)
        remove_trash(db, id)
    else:
        for item in trash_listing(db):
            remove_trash(db, item.id)
    db.commit()


def part_path(db, row):
    return resolve(data_dir(db) / "uploads", f"{row.id}.part")


def upload_out(row):
    return UploadOut(
        id=row.id,
        dir=row.dir,
        name=row.name,
        size=row.size,
        chunk_size=row.chunk_size,
        chunk_count=(row.size + row.chunk_size - 1) // row.chunk_size,
        received=sorted(row.received),
        expires_at=row.expires_at,
    )


def get_upload(db, id):
    row = db.get(UploadSession, id)
    if row is None or row.expires_at <= utcnow():
        raise HTTPException(404, "上传会话不存在或已过期")
    return row


@locked
def start_upload(db, body):
    require(drive_path(db, body.dir), directory=True)
    valid_name(body.name)
    row = UploadSession(
        **body.model_dump(),
        chunk_size=CHUNK_SIZE,
        received=[],
        expires_at=utcnow() + timedelta(hours=24),
    )
    db.add(row)
    db.flush()
    with part_path(db, row).open("xb") as file:
        file.truncate(row.size)
    db.commit()
    return upload_out(row)


def write_chunk(db, id, n, stream):
    """Stream one chunk into its slot of the part file.

    Chunks own disjoint byte ranges, so the body is written outside the drive lock: a slow
    upload must not block other drive operations or the other chunks in flight. Only the
    `received` bookkeeping is locked, re-read each time so concurrent chunks don't drop
    each other's updates.
    """
    with _lock:
        row = get_upload(db, id)
        if n < 0 or n >= upload_out(row).chunk_count:
            raise HTTPException(400, "分片序号超出范围")
        expected = min(row.chunk_size, row.size - n * row.chunk_size)
        row.received = [index for index in row.received if index != n]
        db.commit()
        part, offset = require(part_path(db, row)), n * row.chunk_size
    length = 0
    with part.open("r+b") as file:
        file.seek(offset)
        while True:
            try:
                block = from_thread.run(stream.__anext__)
            except StopAsyncIteration:
                break
            length += len(block)
            if length > expected:
                raise HTTPException(400, "分片长度不正确")
            file.write(block)
    if length != expected:
        raise HTTPException(400, "分片长度不正确")
    with _lock:
        row = get_upload(db, id)
        db.refresh(row)
        row.received = sorted({*row.received, n})
        db.commit()
        return upload_out(row)


@locked
def complete_upload(db, id):
    row = get_upload(db, id)
    if row.received != list(range(upload_out(row).chunk_count)):
        raise HTTPException(409, "还有分片未上传")
    source = require(part_path(db, row))
    if source.stat().st_size != row.size:
        raise HTTPException(409, "上传文件大小不正确")
    parent = require(drive_path(db, row.dir), directory=True)
    target = available(parent, row.name, False)
    os.replace(source, target)
    result = index_path(db, relative(db, target))
    db.delete(row)
    db.commit()
    return entry(result)


@locked
def cancel_upload(db, id):
    row = get_upload(db, id)
    part_path(db, row).unlink(missing_ok=True)
    db.delete(row)
    db.commit()


@locked
def cleanup(db):
    cutoff = utcnow() - timedelta(days=30)
    for item in trash_listing(db):
        if item.deleted_at < cutoff:
            remove_trash(db, item.id)
    for row in db.scalars(select(UploadSession).where(UploadSession.expires_at <= utcnow())):
        part_path(db, row).unlink(missing_ok=True)
        db.delete(row)
    db.commit()


def copy_agent(db, rel, target):
    source = require(root_path(db, "agent", rel))
    if source.is_dir():
        target.mkdir()
        for child in children(db, "agent", rel):
            name = valid_name(Path(child).name)
            copy_agent(db, child, target / name)
    else:
        shutil.copy2(source, target, follow_symlinks=False)


@locked
def import_agent(db, rel, to):
    source = require(root_path(db, "agent", rel))
    parent = ensure_parents(db, to)
    target = available(parent, source.name, source.is_dir())
    copy_agent(db, rel, target)
    row = index_tree(db, relative(db, target))
    db.commit()
    return entry(row)


def attachment_rows(db, task_id):
    return list(
        db.scalars(
            live_rows(db)
            .join(TaskAttachment, TaskAttachment.file_id == DriveFile.id)
            .where(TaskAttachment.task_id == task_id)
            .order_by(TaskAttachment.created_at, TaskAttachment.id)
        )
    )


def attachment_paths(db, task_id, app_config=None):
    root = (app_config.data_dir if app_config else data_dir(db)) / "drive"
    paths = []
    for row in attachment_rows(db, task_id):
        try:
            paths.append(str(require(resolve(root, row.path))))
        except HTTPException:
            continue
    return paths


def require_task(db, id):
    row = db.get(Task, id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(404, "任务不存在")


@locked
def attachments(db, task_id):
    require_task(db, task_id)
    return [entry(row) for row in attachment_rows(db, task_id) if on_disk(db, row.path)]


@locked
def attach(db, task_id, file_id):
    require_task(db, task_id)
    get_file(db, file_id)
    existing = db.scalar(
        select(TaskAttachment).where(
            TaskAttachment.task_id == task_id, TaskAttachment.file_id == file_id
        )
    )
    if existing is None:
        db.add(TaskAttachment(task_id=task_id, file_id=file_id))
        db.commit()
    return attachments(db, task_id)


@locked
def detach(db, task_id, file_id):
    require_task(db, task_id)
    db.execute(
        delete(TaskAttachment).where(
            TaskAttachment.task_id == task_id, TaskAttachment.file_id == file_id
        )
    )
    db.commit()
    return attachments(db, task_id)
