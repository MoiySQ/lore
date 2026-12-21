"""Learning API shared by the desktop runtime and the compatibility test entry point."""
from __future__ import annotations

from fastapi import FastAPI

from .routers import (
    browser, chat, courses, export, generate, home, lessons, memory, misconceptions,
    plugins, practice, quality, records, settings_router, uploads, workspace, workspace_files,
)


def register_learning_routes(app: FastAPI) -> None:
    for module in (
        browser, chat, settings_router, workspace, uploads, courses, misconceptions, memory, lessons,
        plugins, quality,
        workspace_files, home, practice, records, export, generate,
    ):
        app.include_router(module.router)
