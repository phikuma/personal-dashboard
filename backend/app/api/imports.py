from fastapi import APIRouter, HTTPException, UploadFile

from app.api.deps import DB
from app.schemas.imports import DidaImportResult
from app.services import dida

router = APIRouter(prefix="/import", tags=["import"])

MAX_BYTES = 20 * 1024 * 1024


@router.post("/dida", response_model=DidaImportResult)
def import_dida(file: UploadFile, db: DB, dry_run: bool = False):
    """Import a Dida / TickTick backup CSV; a dry run only reports what it would do."""
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "文件太大")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "文件不是 UTF-8 编码的 CSV") from exc
    return dida.run(db, text, dry_run)
