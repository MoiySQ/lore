"""Desktop account snapshots over WebDAV."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zlib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from stat import S_IFLNK, S_IFMT
from typing import BinaryIO, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import config, course_jobs
from .scope import account_id, scoped
from .sync_changes import describe_changes as describe_changes

router = APIRouter(prefix="/api/desktop-sync", tags=["desktop sync"])
SYNC_PATH = "/api/desktop-sync/run"
# The filename is part of the existing WebDAV snapshot contract.
SNAPSHOT = "studymate-sync-v1.zip"
ARCHIVE_LIMIT = 64 * 1024 * 1024
EXPANDED_LIMIT = 128 * 1024 * 1024
MAX_FILES = 10000
ROOTS = ("sessions", "uploads", "workspace/.learning", "learning-activity.sqlite3")
_reserved_windows = re.compile(r"(?i)(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])")
_passwords: dict[str, str] = {}
_reading: dict[str, int] = {}
_syncing: set[str] = set()


class SettingsInput(BaseModel):
    url: str = Field(max_length=2048)
    username: str = Field(default="", max_length=256)
    password: str | None = Field(default=None, max_length=1024)


class SyncInput(BaseModel):
    choice: Literal["auto", "upload", "download"] = "auto"
    expected_remote: str | None = None
    expected_local: str | None = None


def begin(uid: str, exclusive: bool) -> bool:
    if uid in _syncing or exclusive and _reading.get(uid):
        return False
    if exclusive:
        _syncing.add(uid)
    else:
        _reading[uid] = _reading.get(uid, 0) + 1
    return True


def end(uid: str, exclusive: bool) -> None:
    if exclusive:
        _syncing.discard(uid)
    elif _reading[uid] == 1:
        del _reading[uid]
    else:
        _reading[uid] -= 1


def settings_file() -> Path:
    return config.DATA_DIR / "webdav" / (account_id.get() + ".json")


def load() -> dict:
    try:
        return json.loads(settings_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def store(settings: dict) -> None:
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        pending = Path(handle.name)
        json.dump(settings, handle, ensure_ascii=False)
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def public(settings: dict) -> dict:
    return {"url": settings.get("url", ""), "username": settings.get("username", ""),
            "password_set": account_id.get() in _passwords, "last_sync": settings.get("last_sync")}


def directory_url(value: str) -> str:
    try:
        url = urlsplit(value.strip())
        local_http = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
        if (not url.hostname or not (url.scheme == "https" or local_http)
                or url.username is not None or url.password is not None or url.query or url.fragment
                or "\\" in value or any(ord(char) < 32 for char in value)):
            raise ValueError
        httpx.URL(value.strip())
    except (ValueError, httpx.InvalidURL):
        raise HTTPException(422, "请输入 HTTPS WebDAV 目录地址，勿加入凭据、查询参数或锚点。") from None
    return urlunsplit((url.scheme, url.netloc, url.path.rstrip("/") + "/", "", ""))


@router.get("/settings")
def get_settings():
    return public(load())


@router.put("/settings")
def save_settings(payload: SettingsInput):
    uid = account_id.get()
    previous = load()
    url, username = directory_url(payload.url), payload.username.strip()
    same = (url, username) == (previous.get("url"), previous.get("username"))
    updated = previous if same else {"url": url, "username": username}
    store(updated)
    if payload.password is not None:
        _passwords[uid] = payload.password
    elif not same:
        _passwords.pop(uid, None)
    return public(updated)


def connection() -> tuple[dict, httpx.Client]:
    settings = load()
    if not settings.get("url"):
        raise HTTPException(422, "请先保存 WebDAV 目录地址。")
    uid = account_id.get()
    if settings["username"] and uid not in _passwords:
        raise HTTPException(422, "请重新输入 WebDAV 密码或应用令牌并保存。")
    auth = (settings["username"], _passwords.get(uid, "")) if settings["username"] else None
    return settings, httpx.Client(auth=auth, follow_redirects=False, timeout=20, trust_env=False)


def http_error(status: int) -> HTTPException:
    if status in (401, 403):
        return HTTPException(502, "WebDAV 拒绝访问，请检查账号、应用令牌和目录权限。")
    if status == 404:
        return HTTPException(502, "WebDAV 目录不存在，请先在服务端创建该目录。")
    if status in (301, 302, 307, 308):
        return HTTPException(502, "WebDAV 返回了跳转，请填写最终的目录地址。")
    return HTTPException(502, f"WebDAV 请求失败（HTTP {status}）。")


def probe(client: httpx.Client, url: str) -> None:
    with client.stream("PROPFIND", url, headers={"Depth": "0"}) as response:
        if response.status_code not in (200, 207):
            raise http_error(response.status_code)


@router.post("/test")
def test_connection():
    settings, client = connection()
    try:
        with client:
            probe(client, settings["url"])
    except httpx.HTTPError:
        raise HTTPException(502, "无法连接 WebDAV，请检查地址、网络和证书。") from None
    return {"ok": True}


def included(name: str) -> bool:
    return (any(name.startswith(root + "/") for root in ROOTS[:-1]) or name == ROOTS[-1]) and not (
        name == "uploads/pending" or name.startswith("uploads/pending/")
        or name.split("/")[-1].endswith((".tmp", ".lock"))
    )


def validate_name(name: str) -> None:
    parts = name.split("/")
    if (not included(name) or len(name) > 1024 or not PurePosixPath(name).parts
            or any(not part or part in (".", "..") or part[-1] in " ."
                   or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                   or _reserved_windows.fullmatch(part.split(".", 1)[0].rstrip())
                   for part in parts)):
        raise HTTPException(422, "同步快照包含无效的文件路径。")


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def portable_file(name: str, payload: bytes) -> bytes:
    path = PurePosixPath(name)
    if path.parent != PurePosixPath("sessions") or path.suffix != ".json":
        return payload
    try:
        session = json.loads(payload)
    except (ValueError, UnicodeError):
        return payload
    if not isinstance(session, dict) or session.get("id") != path.stem:
        return payload
    for key in ("workspace", "active"):
        if key in session:
            session[key] = None
    session.pop("chat_recipient", None)
    return json.dumps(session, ensure_ascii=False, indent=2).encode()


def capture(root: Path) -> dict[str, bytes]:
    if is_link(root):
        raise HTTPException(422, "学习目录包含链接，无法创建同步快照。")
    if (root / "learning-activity.sqlite3-wal").exists() or (root / "learning-activity.sqlite3-journal").exists():
        raise HTTPException(409, "作答数据库正在写入，请稍后再同步。")
    files = {}
    total = 0
    for relative in ROOTS:
        base = root / relative
        if any(is_link(root / Path(*PurePosixPath(relative).parts[:i]))
               for i in range(1, len(PurePosixPath(relative).parts) + 1)):
            raise HTTPException(422, "学习目录包含链接，无法创建同步快照。")
        for path in base.rglob("*") if base.is_dir() else [base]:
            name = path.relative_to(root).as_posix()
            if not included(name):
                continue
            if is_link(path):
                raise HTTPException(422, "学习目录包含链接，无法创建同步快照。")
            if not path.is_file():
                continue
            validate_name(name)
            check_limits(len(files) + 1, total + path.stat().st_size)
            with path.open("rb") as source:
                raw = source.read(EXPANDED_LIMIT - total + 1)
            check_limits(len(files) + 1, total + len(raw))
            payload = portable_file(name, raw)
            total += len(payload)
            check_limits(len(files) + 1, total)
            files[name] = payload
    validate_entries(files)
    return files


def digest(files: dict[str, bytes]) -> str:
    entries = [(name, hashlib.sha256(data).hexdigest()) for name, data in sorted(files.items())]
    return hashlib.sha256(json.dumps(entries, ensure_ascii=False).encode()).hexdigest()


def check_limits(count: int, expanded: int) -> None:
    if count > MAX_FILES or expanded > EXPANDED_LIMIT:
        raise HTTPException(413, "学习数据超过同步快照当前的大小或文件数量限制。")


def validate_entries(paths) -> None:
    names = {name.casefold() for name in paths}
    if len(names) != len(paths):
        raise HTTPException(422, "同步快照包含重复的文件路径。")
    for name in paths:
        validate_name(name)
        if any(parent.as_posix().casefold() in names for parent in PurePosixPath(name).parents):
            raise HTTPException(422, "同步快照的文件与目录路径冲突。")


def encode(files: dict[str, bytes]) -> bytes:
    check_limits(len(files), sum(map(len, files.values())))
    validate_entries(files)
    archive = io.BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as snapshot:
        expanded = 0
        for name, data in files.items():
            payload = portable_file(name, data)
            expanded += len(payload)
            check_limits(len(files), expanded)
            snapshot.writestr(name, payload)
            if archive.tell() > ARCHIVE_LIMIT:
                raise HTTPException(413, "压缩后的学习数据超过 64 MiB。")
    if archive.tell() > ARCHIVE_LIMIT:
        raise HTTPException(413, "压缩后的学习数据超过 64 MiB。")
    return archive.getvalue()


def decode(data: bytes | BinaryIO) -> dict[str, bytes]:
    if isinstance(data, bytes) and len(data) > ARCHIVE_LIMIT:
        raise HTTPException(413, "WebDAV 快照超过 64 MiB。")
    try:
        with ZipFile(io.BytesIO(data) if isinstance(data, bytes) else data) as snapshot:
            rows = snapshot.infolist()
            check_limits(len(rows), sum(row.file_size for row in rows))
            validate_entries([row.filename for row in rows])
            files = {}
            total = 0
            for row in rows:
                if S_IFMT(row.external_attr >> 16) == S_IFLNK:
                    raise ValueError
                payload = portable_file(row.filename, snapshot.read(row))
                total += len(payload)
                check_limits(len(rows), total)
                files[row.filename] = payload
            return files
    except (BadZipFile, EOFError, zlib.error, ValueError, RuntimeError, NotImplementedError):
        raise HTTPException(422, "WebDAV 上的文件不是有效的 Lore 同步快照。") from None


def download(client: httpx.Client, url: str) -> tuple[dict[str, bytes] | None, str | None]:
    with client.stream("GET", url, headers={"Accept-Encoding": "identity", "Cache-Control": "no-cache"}) as response:
        if response.status_code == 404:
            return None, None
        if response.status_code != 200:
            raise http_error(response.status_code)
        with tempfile.TemporaryFile(dir=config.DATA_DIR) as archive:
            size = 0
            for chunk in response.iter_bytes(chunk_size=64 * 1024):
                size += len(chunk)
                if size > ARCHIVE_LIMIT:
                    raise HTTPException(413, "WebDAV 快照超过 64 MiB。")
                archive.write(chunk)
            return decode(archive), response.headers.get("etag")


def upload(client: httpx.Client, url: str, files: dict[str, bytes], exists: bool, etag: str | None) -> None:
    if exists and (not etag or not etag.startswith('"') or not etag.endswith('"')):
        raise HTTPException(409, "WebDAV 未返回可用于安全覆盖的强 ETag，云端文件已保留。")
    condition = {"If-Match": etag} if exists else {"If-None-Match": "*"}
    content = encode(files)
    response = client.put(url, content=content, headers={"Content-Type": "application/zip", **condition})
    if response.status_code in (409, 412, 423):
        raise HTTPException(409, "云端文件已变化或正被锁定，请重新同步。")
    if response.status_code not in (200, 201, 204):
        raise http_error(response.status_code)


def recover_interrupted() -> None:
    accounts = config.DATA_DIR
    for rollback in accounts.glob(".webdav-rollback-*"):
        uid = rollback.name.removeprefix(".webdav-rollback-")
        if not rollback.is_dir() or is_link(rollback) or uid != "local":
            continue
        profile = accounts / uid
        if not profile.exists():
            rollback.rename(profile)
        else:
            retain_backup(rollback, uid)


def retain_backup(rollback: Path, uid: str) -> Path:
    backups = config.DATA_DIR / "sync-backups"
    backups.mkdir(exist_ok=True)
    destination = backups / f"{uid}-{uuid4().hex}"
    for path in rollback.glob("settings.json*"):
        if path.name == "settings.json" or path.name.startswith("settings.json.corrupt-"):
            if path.is_file() and not is_link(path):
                path.unlink()
    rollback.rename(destination)
    return destination


def restore(root: Path, files: dict[str, bytes]) -> Path:
    rollback = root.with_name(".webdav-rollback-" + root.name)
    if rollback.exists():
        raise HTTPException(409, "存在待恢复的同步备份，请先重启桌面应用。")
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".webdav-stage-") as work:
        stage = Path(work) / "account"

        def skip(directory: str, names: list[str]) -> set[str]:
            relative = Path(directory).relative_to(root).as_posix()
            if relative == ".":
                return set(names) & {"sessions", "uploads", "learning-activity.sqlite3", "exports"}
            if relative == "workspace":
                return set(names) & {".learning"}
            return set()

        if any(is_link(path) for path in root.rglob("*")):
            raise HTTPException(422, "学习目录包含链接，无法应用同步快照。")
        shutil.copytree(root, stage, ignore=skip)
        pending = root / "uploads" / "pending"
        if pending.is_dir():
            shutil.copytree(pending, stage / "uploads" / "pending")
        for name, data in files.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if ROOTS[-1] in files:
            with closing(sqlite3.connect((stage / ROOTS[-1]).as_uri() + "?mode=ro", uri=True)) as db:
                if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise HTTPException(422, "云端作答数据库未通过完整性检查。")
        (stage / "workspace" / ".learning" / "subjects").mkdir(parents=True, exist_ok=True)
        root.rename(rollback)
        try:
            stage.rename(root)
        except OSError:
            rollback.rename(root)
            raise
        return retain_backup(rollback, root.name)


@router.post("/run")
def sync(request: SyncInput):
    uid = account_id.get()
    with course_jobs.database() as db:
        job = course_jobs.latest(db, uid)
        if job and job["status"] in course_jobs.ACTIVE:
            raise HTTPException(409, "课件正在生成，请等任务结束后再同步。")
    settings, client = connection()
    root = scoped(config.DATA_DIR)
    url = settings["url"] + SNAPSHOT
    backup = None
    try:
        with client:
            probe(client, settings["url"])
            local = capture(root)
            remote, etag = download(client, url)
            here, there = digest(local), digest(remote) if remote is not None else None
            baseline = settings.get("baseline")
            choice = request.choice
            if choice != "auto" and (here != request.expected_local or there != request.expected_remote):
                raise HTTPException(409, "确认后数据又发生了变化，请重新比较。")
            if here == there or remote is None and not local and baseline is None:
                result = "unchanged"
            elif choice == "upload" or choice == "auto" and (
                remote is None and baseline is None or there is not None and there == baseline
            ):
                if remote is not None and choice == "upload":
                    backups = config.DATA_DIR / "sync-backups"
                    backups.mkdir(exist_ok=True)
                    backup = backups / f"{uid}-cloud-{uuid4().hex}.zip"
                    backup.write_bytes(encode(remote))
                upload(client, url, local, remote is not None, etag)
                there, result = here, "uploaded"
            elif remote is not None and (choice == "download" or choice == "auto" and (
                here == baseline or not local and baseline is None
            )):
                backup = restore(root, remote)
                result = "downloaded"
            else:
                return {"result": "conflict", "local": here, "remote": there,
                        "changes": describe_changes(local, remote or {}),
                        "backup_dir": str(config.DATA_DIR / "sync-backups")}
            settings.update(baseline=there, last_sync=datetime.now(timezone.utc).isoformat())
            store(settings)
    except httpx.HTTPError:
        raise HTTPException(502, "WebDAV 连接中断，请检查网络和证书后重试。") from None
    except sqlite3.DatabaseError:
        raise HTTPException(422, "云端作答数据库无法读取。") from None
    except OSError:
        raise HTTPException(500, "本机文件无法读取或写入，可能正在被其他程序使用。") from None
    return {"result": result, "last_sync": settings["last_sync"], "backup": str(backup) if backup else None}
