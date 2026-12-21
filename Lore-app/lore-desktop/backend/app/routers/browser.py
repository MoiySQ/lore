"""Open research links in a locally installed browser.

The desktop runtime is local-only, so this command can hand off a URL to the
user's installed Edge, Chrome or Firefox without scraping browser contents.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api/browser", tags=["browser"])


def _candidates(browser: str) -> list[str]:
    if browser == "default":
        return []
    if sys.platform == "win32":
        roots = [os.getenv("PROGRAMFILES"), os.getenv("PROGRAMFILES(X86)"), os.getenv("LOCALAPPDATA")]
        names = {
            "edge": ["Microsoft\\Edge\\Application\\msedge.exe"],
            "chrome": ["Google\\Chrome\\Application\\chrome.exe"],
            "firefox": ["Mozilla Firefox\\firefox.exe"],
        }.get(browser, [])
        return [str(Path(root) / name) for root in roots if root for name in names]
    names = {"edge": "microsoft-edge", "chrome": "google-chrome", "firefox": "firefox"}
    return [names[browser]] if browser in names else []


@router.get("/open")
def open_browser(url: str = Query(..., min_length=8, max_length=4000),
                 browser: str = Query("default", pattern="^(default|edge|chrome|firefox)$")) -> dict[str, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(422, "只允许打开 http 或 https 链接")
    executable = next((candidate for candidate in _candidates(browser)
                       if Path(candidate).is_file() or shutil.which(candidate)), None)
    try:
        if executable:
            subprocess.Popen([executable, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            used = browser
        elif browser != "default":
            raise HTTPException(404, f"未找到已安装的{browser}浏览器")
        elif sys.platform == "win32":
            os.startfile(url)  # type: ignore[attr-defined]
            used = "default"
        else:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            used = "default"
    except OSError as exc:
        raise HTTPException(503, "无法启动本地浏览器") from exc
    return {"ok": "true", "browser": used}
