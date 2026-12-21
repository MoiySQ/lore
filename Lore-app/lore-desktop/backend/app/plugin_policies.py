"""Persistent plugin policies with atomic updates and optimistic revisions."""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import RLock
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import config
from .plugin_contracts import PluginPolicy, PluginScope

_LOCK = RLock()
_NAME = "plugin-policies.json"


class PluginPolicyState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = 0
    policies: dict[str, PluginPolicy] = Field(default_factory=dict)


def _path() -> Path:
    return config.DATA_DIR / _NAME


def load() -> PluginPolicyState:
    with _LOCK:
        try:
            return PluginPolicyState.model_validate_json(_path().read_bytes())
        except (FileNotFoundError, OSError, ValueError):
            return PluginPolicyState()


def save(state: PluginPolicyState) -> PluginPolicyState:
    target = _path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temporary.write_text(state.model_dump_json(), encoding="utf-8")
    os.replace(temporary, target)
    return state


def get(plugin_id: str) -> PluginPolicy:
    return load().policies.get(plugin_id, PluginPolicy())


def allows(plugin_id: str, scope: PluginScope, course: str | None = None) -> bool:
    from .plugin_contracts import policy_allows
    return policy_allows(get(plugin_id), plugin_id, scope, course)


def update(plugin_id: str, patch: dict[str, Any], expected_revision: int | None = None) -> PluginPolicyState:
    with _LOCK:
        state = load()
        if expected_revision is not None and state.revision != expected_revision:
            raise ValueError("插件设置已被其他窗口更新，请重新读取")
        current = state.policies.get(plugin_id, PluginPolicy())
        state.policies[plugin_id] = PluginPolicy.model_validate({**current.model_dump(), **patch})
        return save(state.model_copy(update={"revision": state.revision + 1}))
