import asyncio
from contextlib import asynccontextmanager
from functools import partial
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import get_reminder_store
from app.api.router import api_router
from app.core.config import get_settings
from app.services.reminders import run_scheduler, send_email


def create_app() -> FastAPI:
    settings = get_settings()
    @asynccontextmanager
    async def lifespan(_app):
        if not settings.reminders_enabled:
            yield
            return

        stop = Event()
        worker = Thread(
            target=run_scheduler, args=(get_reminder_store(), partial(send_email, settings), stop),
            name="registry-reminders", daemon=True,
        )
        worker.start()
        try:
            yield
        finally:
            stop.set()
            await asyncio.to_thread(worker.join)

    app = FastAPI(title=settings.app_name, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
