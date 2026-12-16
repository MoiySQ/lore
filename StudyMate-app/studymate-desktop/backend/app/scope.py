from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path

account_id: ContextVar[str | None] = ContextVar("account_id", default=None)


def scoped(path: Path) -> Path:
    uid = account_id.get()
    if uid is None:
        return path
    from .config import DATA_DIR

    return DATA_DIR / ("local" if uid == "local" else "accounts/" + uid) / path.relative_to(DATA_DIR)


def account_workspace() -> Path | None:
    if account_id.get() is None:
        return None
    from .config import DATA_DIR

    return scoped(DATA_DIR) / "workspace"


def check_workspace(path: Path) -> Path:
    allowed = account_workspace()
    if allowed is None:
        return path
    if path != allowed:
        raise ValueError("账号模式只能使用自己的学习空间")
    return allowed
