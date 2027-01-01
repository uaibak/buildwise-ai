from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    auth,
    construction,
    conversations,
    models,
    preferences,
    projects,
    providers,
    requests,
    usage,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(preferences.router)
api_router.include_router(providers.router)
api_router.include_router(models.router)
api_router.include_router(requests.router)
api_router.include_router(conversations.router)
api_router.include_router(usage.router)
api_router.include_router(admin.router)
api_router.include_router(construction.router)
api_router.include_router(projects.router)
