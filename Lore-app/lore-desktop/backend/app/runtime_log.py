"""课程任务运行日志：只进文件，不进用户界面。

每个课程任务在应用数据目录的 ``runtime-logs/course-jobs/<job_id>.log``
追加 JSON Lines 记录。记录包含阶段、模型统计、校验明细与异常堆栈，
所有文本写入前统一脱敏，避免把 API Key 等凭据带进可分享的日志。
"""
from __future__ import annotations

import json
import logging
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from uuid import UUID

from . import config
from .errors import redact_text

logger = logging.getLogger(__name__)

_LINE_LIMIT = 40000
_lock = threading.Lock()


def directory() -> Path:
    return config.DATA_DIR / "runtime-logs" / "course-jobs"


def log_path(job_id: str) -> Path:
    try:
        normalized = str(UUID(str(job_id)))
    except (TypeError, ValueError):
        raise ValueError("课程任务编号不合法") from None
    return directory() / f"{normalized}.log"


def _serialize(packet: dict[str, Any]) -> str:
    try:
        text = json.dumps(packet, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = json.dumps({key: str(value) for key, value in packet.items()}, ensure_ascii=False)
    text = redact_text(text, limit=0)
    if len(text) > _LINE_LIMIT:
        text = f"{text[:_LINE_LIMIT]}…（截断，共 {len(text)} 字符）"
    return text


def append(job_id: str, event: str, **fields: Any) -> None:
    """Append one event. Logging failures never break course generation."""
    packet: dict[str, Any] = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "event": event,
        **fields,
    }
    line = _serialize(packet)
    try:
        path = log_path(job_id)
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as output:
                output.write(line + "\n")
    except (OSError, ValueError):
        logger.debug("Could not write course runtime log", exc_info=True)


def log_exception(job_id: str, event: str, exc: BaseException, **fields: Any) -> None:
    """Append an exception record including its formatted traceback."""
    append(
        job_id,
        event,
        error_type=type(exc).__name__,
        error_detail=str(exc),
        traceback="".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
        **fields,
    )


def read(job_id: str) -> str | None:
    try:
        path = log_path(job_id)
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
