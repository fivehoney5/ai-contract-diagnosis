from fastapi import APIRouter

from app.api.routes import analyses, auth, external, health, reminders

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(external.router)
api_router.include_router(auth.router)
api_router.include_router(analyses.router)
api_router.include_router(reminders.router)
