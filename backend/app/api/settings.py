import httpx
from fastapi import APIRouter, HTTPException, Request

from app.api.deps import DB
from app.models import Settings
from app.runner.prompts import REPORT_TEMPLATES
from app.schemas.common import Result
from app.schemas.settings import SettingsOut, SettingsPatch
from app.services import bark
from app.services.reminders import recompute_all

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def get_settings(db: DB):
    return effective(db.get(Settings, 1))


@router.patch("", response_model=SettingsOut)
def update_settings(body: SettingsPatch, db: DB):
    row = db.get(Settings, 1)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    if "timezone" in body.model_fields_set:
        recompute_all(db)
    db.commit()
    return effective(row)


@router.post("/bark/test", response_model=Result)
def test_bark(db: DB, request: Request):
    row = db.get(Settings, 1)
    if not row.bark_url:
        raise HTTPException(400, "Bark URL is not configured")
    try:
        bark.send(
            row.bark_url,
            "Personal Dashboard",
            "测试推送：Bark 配置成功",
            request.app.state.config.public_base_url,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Bark request failed") from exc
    return Result()


def effective(row):
    values = {c.name: getattr(row, c.name) for c in Settings.__table__.columns}
    for kind, default in REPORT_TEMPLATES.items():
        key = f"report_template_{kind}"
        values[key] = values[key] if values[key] is not None else default
    return values
