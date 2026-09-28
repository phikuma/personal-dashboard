from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.api.deps import DB
from app.schemas.common import Result
from app.schemas.drive import (
    AttachmentInput,
    DriveEntry,
    DriveListing,
    DriveRoot,
    ImportInput,
    MoveInput,
    PathInput,
    PathsInput,
    RenameInput,
    TrashItem,
    UploadInput,
    UploadSession,
)
from app.services import drive as service

router = APIRouter(tags=["drive"])


@router.get("/drive/list", response_model=DriveListing)
def list_drive(db: DB, root: DriveRoot = "drive", path: str = ""):
    return service.listing(db, root, path)


@router.get(
    "/drive/raw",
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
def raw_drive_file(db: DB, path: str, root: DriveRoot = "drive", download: bool = False):
    file = service.root_path(db, root, path)
    if not file.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(
        file,
        filename=file.name,
        media_type=service.mime(file) or "application/octet-stream",
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/drive/files/{id}", response_model=DriveEntry)
def get_drive_file(id: str, db: DB):
    return service.entry(service.get_file(db, id))


@router.get("/drive/search", response_model=list[DriveEntry])
def search_drive(db: DB, q: str = Query(min_length=1), limit: int = Query(50, ge=1)):
    return service.search(db, q, limit)


@router.post("/drive/folders", response_model=DriveEntry, status_code=201)
def create_drive_folder(body: PathInput, db: DB):
    return service.mkdir(db, body.path)


@router.post("/drive/rename", response_model=DriveEntry)
def rename_drive_file(body: RenameInput, db: DB):
    return service.rename(db, body.path, body.name)


@router.post("/drive/move", response_model=list[DriveEntry])
def move_drive_files(body: MoveInput, db: DB):
    return service.move(db, body.paths, body.to)


@router.post("/drive/delete", response_model=Result)
def delete_drive_files(body: PathsInput, db: DB):
    service.trash(db, body.paths)
    return Result()


@router.get("/drive/trash", response_model=list[TrashItem])
def get_drive_trash(db: DB):
    return service.trash_listing(db)


@router.post("/drive/trash/{id}/restore", response_model=DriveEntry)
def restore_drive_file(id: str, db: DB):
    return service.restore(db, id)


@router.delete("/drive/trash/{id}", response_model=Result)
def purge_drive_file(id: str, db: DB):
    service.purge(db, id)
    return Result()


@router.delete("/drive/trash", response_model=Result)
def empty_drive_trash(db: DB):
    service.purge(db)
    return Result()


@router.post("/drive/uploads", response_model=UploadSession, status_code=201)
def create_drive_upload(body: UploadInput, db: DB):
    return service.start_upload(db, body)


@router.get("/drive/uploads/{id}", response_model=UploadSession)
def get_drive_upload(id: str, db: DB):
    return service.upload_out(service.get_upload(db, id))


@router.put(
    "/drive/uploads/{id}/chunks/{n}",
    response_model=UploadSession,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
def upload_drive_chunk(id: str, n: int, request: Request, db: DB):
    return service.write_chunk(db, id, n, request.stream())


@router.post("/drive/uploads/{id}/complete", response_model=DriveEntry)
def complete_drive_upload(id: str, db: DB):
    return service.complete_upload(db, id)


@router.delete("/drive/uploads/{id}", response_model=Result)
def cancel_drive_upload(id: str, db: DB):
    service.cancel_upload(db, id)
    return Result()


@router.post("/drive/import", response_model=DriveEntry, status_code=201)
def import_drive_file(body: ImportInput, db: DB):
    return service.import_agent(db, body.path, body.to)


@router.get("/tasks/{id}/attachments", response_model=list[DriveEntry])
def get_task_attachments(id: str, db: DB):
    return service.attachments(db, id)


@router.post("/tasks/{id}/attachments", response_model=list[DriveEntry])
def add_task_attachment(id: str, body: AttachmentInput, db: DB):
    return service.attach(db, id, body.file_id)


@router.delete("/tasks/{id}/attachments/{file_id}", response_model=list[DriveEntry])
def remove_task_attachment(id: str, file_id: str, db: DB):
    return service.detach(db, id, file_id)
