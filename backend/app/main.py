import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api import (
    agent,
    badge,
    calendar,
    chat,
    drive,
    focus,
    folders,
    ics,
    imports,
    knowledge,
    lists,
    review,
    sections,
    settings,
    tags,
    tasks,
    views,
)
from app.core.config import Config, config
from app.core.db import SessionLocal, make_engine
from app.mcp import create_mcp
from app.models import Settings, TaskList
from app.services.focus import tick as focus_tick
from app.services.ordering import container, key_for
from app.services.scheduler import drive_reconcile, start_scheduler


def ensure_defaults(factory):
    with factory() as db:
        if db.get(Settings, 1) is None:
            db.add(Settings(id=1))
        if db.scalar(select(TaskList).where(TaskList.is_inbox.is_(True))) is None:
            db.add(
                TaskList(
                    name="收集箱",
                    is_inbox=True,
                    knowledge_scope="personal",
                    sort_key=key_for(db, TaskList, container(TaskList, folder_id=None)),
                )
            )
        db.commit()


def create_app(app_config: Config | None = None, session_factory=None):
    settings_config = app_config or config
    if session_factory is None:
        session_factory = (
            SessionLocal
            if app_config is None
            else sessionmaker(make_engine(settings_config.db_url), expire_on_commit=False)
        )

    session_factory.configure(info={"data_dir": settings_config.data_dir})
    mcp = create_mcp(session_factory, settings_config)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/", stateless_http=True, json_response=True
    )

    @asynccontextmanager
    async def lifespan(app):
        if settings_config.database_url is None:
            settings_config.data_dir.mkdir(parents=True, exist_ok=True)
        for name in ("drive", "trash", "uploads"):
            (settings_config.data_dir / name).mkdir(parents=True, exist_ok=True)
        ensure_defaults(session_factory)
        scan = asyncio.create_task(
            asyncio.to_thread(drive_reconcile, session_factory, settings_config)
        )
        scheduler = (
            start_scheduler(session_factory, settings_config)
            if settings_config.scheduler_enabled
            else None
        )
        app.state.scheduler = scheduler
        try:
            focus_tick(session_factory, settings_config, scheduler)
            async with mcp.session_manager.run():
                yield
        finally:
            await scan
            if scheduler:
                scheduler.shutdown(wait=True)

    app = FastAPI(
        title="Personal Dashboard",
        lifespan=lifespan,
        generate_unique_id_function=lambda route: route.name,
    )
    app.state.scheduler = None
    app.state.config = settings_config
    app.state.session_factory = session_factory
    for router in (
        agent.router,
        badge.router,
        calendar.router,
        chat.router,
        drive.router,
        ics.router,
        imports.router,
        knowledge.router,
        settings.router,
        focus.router,
        folders.router,
        lists.router,
        review.router,
        sections.router,
        tasks.router,
        tags.router,
        views.router,
    ):
        app.include_router(router, prefix="/api/v1")
    app.include_router(ics.public_router)
    app.mount("/mcp", mcp_app)
    dist = settings_config.frontend_dist.resolve()
    if dist.is_dir():

        @app.get("/{path:path}", include_in_schema=False, response_model=None)
        def spa(path: str):
            if path.startswith("api"):
                raise HTTPException(404, "Not found")
            file = (dist / path).resolve()
            if file.is_relative_to(dist) and file.is_file():
                return FileResponse(file)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
