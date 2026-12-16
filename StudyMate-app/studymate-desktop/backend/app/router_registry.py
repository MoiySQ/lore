"""Learning API shared by the desktop runtime and the compatibility test entry point."""
from __future__ import annotations

from fastapi import FastAPI

from .routers import (
    chat, courses, export, generate, home, lessons, memory, misconceptions,
    practice, production, records, settings_router, uploads, workspace, workspace_files,
)


def register_learning_routes(app: FastAPI) -> None:
    for module in (
        chat, settings_router, workspace, uploads, courses, misconceptions, memory, lessons,
        workspace_files, home, practice, records, export, generate, production,
    ):
        app.include_router(module.router)
