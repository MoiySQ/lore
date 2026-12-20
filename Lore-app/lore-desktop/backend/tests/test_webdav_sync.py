from __future__ import annotations

import hashlib
import io
import json
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from zipfile import ZipFile

import pytest
from fastapi import HTTPException

from app import config, course_jobs, learning_activity, webdav_sync as sync
from app.scope import account_id


@pytest.mark.parametrize("failure", [EOFError, zlib.error])
def test_snapshot_read_errors_report_invalid_snapshot(monkeypatch, failure):
    data = sync.encode({"sessions/notes.json": b"{}"})

    def unreadable(*args):
        raise failure

    monkeypatch.setattr(ZipFile, "read", unreadable)
    with pytest.raises(HTTPException, match="有效的 Lore 同步快照") as error:
        sync.decode(data)
    assert error.value.status_code == 422


@pytest.fixture
def dav():
    state = {"data": None, "fail_write": False}

    class Handler(BaseHTTPRequestHandler):
        def etag(self):
            return '"' + hashlib.sha256(state["data"]).hexdigest() + '"'

        def log_message(self, *_args):
            pass

        def do_PROPFIND(self):
            assert self.headers["Depth"] == "0"
            self.send_response(207)
            self.end_headers()

        def do_GET(self):
            if state["data"] is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("ETag", self.etag())
            self.end_headers()
            self.wfile.write(state["data"])

        def do_PUT(self):
            # Drain even a rejected upload before closing the connection. On Windows
            # unread bytes can reset the socket before the client receives the 412.
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            matches = (
                self.headers.get("If-Match") == self.etag() if state["data"] is not None
                else self.headers.get("If-None-Match") == "*"
            )
            if not matches or state["fail_write"]:
                self.send_response(412)
            else:
                state["data"] = payload
                self.send_response(201)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/dav/", state
        finally:
            server.shutdown()
            thread.join(5)


def test_two_desktops_sync_without_mixing_credentials_or_overwriting_changes(tmp_path, monkeypatch, dav):
    url, remote = dav
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(sync, "_passwords", {})
    course_jobs.initialize()
    devices = ("a" * 32, "b" * 32)
    profiles = [tmp_path / "accounts" / uid for uid in devices]
    for profile in profiles:
        (profile / "sessions").mkdir(parents=True)
        (profile / "settings.json").write_text("local credentials", encoding="utf-8")

    def run(index, choice="auto", **kwargs):
        token = account_id.set(devices[index])
        try:
            if not sync.load():
                sync.save_settings(sync.SettingsInput(url=url, username="device", password="secret"))
            return sync.sync(sync.SyncInput(choice=choice, **kwargs))
        finally:
            account_id.reset(token)

    a, b = (profile / "sessions" / "notes.json" for profile in profiles)
    a.write_text(json.dumps({"id": "notes", "title": "first", "workspace": str(profiles[0] / "workspace"),
                             "active": {"provider_id": "only-on-first-device"}}), encoding="utf-8")
    token = account_id.set(devices[0])
    try:
        with learning_activity.database() as db:
            db.execute("INSERT INTO positions VALUES ('course', 'lesson', 1)")
    finally:
        account_id.reset(token)
    assert run(0)["result"] == "uploaded"
    snapshot = sync.decode(remote["data"])
    assert set(snapshot) == {"sessions/notes.json", "learning-activity.sqlite3"}
    assert json.loads(snapshot["sessions/notes.json"]) == {
        "id": "notes", "title": "first", "workspace": None, "active": None,
    }
    assert "secret" not in (tmp_path / "webdav" / (devices[0] + ".json")).read_text()
    assert run(1)["result"] == "downloaded"
    assert b.read_bytes() == snapshot["sessions/notes.json"]
    assert (profiles[1] / "settings.json").read_text() == "local credentials"
    token = account_id.set(devices[1])
    try:
        assert "course" in learning_activity.positions()
    finally:
        account_id.reset(token)
    assert run(1)["result"] == "unchanged"

    pending = profiles[1] / "uploads" / "pending" / "unsent.txt"
    pending.parent.mkdir(parents=True)
    pending.write_bytes(b"keep this local")
    a.write_bytes(b"revision from first device")
    b.write_bytes(b"revision from second device")
    assert run(0)["result"] == "uploaded"
    conflict = run(1)
    assert conflict["result"] == "conflict"
    assert b.read_bytes() == b"revision from second device"
    assert sync.decode(remote["data"])["sessions/notes.json"] == a.read_bytes()
    expected = dict(expected_local=conflict["local"], expected_remote=conflict["remote"])
    remote["fail_write"] = True
    with pytest.raises(HTTPException) as exc:
        run(1, "upload", **expected)
    assert exc.value.status_code == 409
    assert run(1, "download", **expected)["result"] == "downloaded"
    assert b.read_bytes() == a.read_bytes()
    assert pending.read_bytes() == b"keep this local"
    assert any(p.read_bytes() == b"revision from second device"
               for p in (tmp_path / "sync-backups").glob("*/sessions/notes.json"))


@pytest.mark.parametrize("name", [
    "sessions/../../accounts.sqlite3", "sessions/a.json:stream", "sessions/COM1",
    "settings.json", "uploads/pending/temp.pdf",
])
def test_rejects_invalid_or_private_snapshot_paths(name):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(name, b"data")
    with pytest.raises(HTTPException) as exc:
        sync.decode(buffer.getvalue())
    assert exc.value.status_code == 422


def test_conflict_reports_business_records_and_ignores_course_file_order():
    def database(*, position, draft):
        import sqlite3
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
                CREATE TABLE positions (slug, node, touched);
                CREATE TABLE drafts (slug, node, content, question, revision, value);
            """)
            db.execute("INSERT INTO positions VALUES ('course', ?, 1)", (position,))
            db.execute("INSERT INTO drafts VALUES ('course', 'lesson', 'v', 'q', 1, ?)", (draft,))
            return db.serialize()

    courses = {
        "workspace/.learning/subjects/course/a.md": b"a",
        "workspace/.learning/subjects/course/b.md": b"b",
    }
    local = {**courses, "sessions/test.json": b'{"title":"old"}', "uploads/a.txt": b"a",
             "learning-activity.sqlite3": database(position="a", draft="old")}
    remote = {**dict(reversed(list(courses.items()))), "sessions/test.json": b'{"title":"new"}',
              "uploads/b.txt": b"b", "learning-activity.sqlite3": database(position="b", draft="new"),
              "workspace/.learning/custom.txt": b"other"}
    summary = sync.describe_changes(local, remote)
    assert summary["courses"]["modified"] == 0
    assert summary["sessions"]["modified"] == 1
    assert summary["attachments"] == {"added": 1, "removed": 1, "modified": 0}
    assert summary["positions"]["modified"] == 1
    assert summary["drafts"]["modified"] == 1
    assert summary["unlisted"]
    remote["workspace/.learning/subjects/course/a.md"] = b"changed"
    assert sync.describe_changes(local, remote)["courses"]["modified"] == 1
    remote["learning-activity.sqlite3"] = b"invalid database"
    summary = sync.describe_changes(local, remote)
    assert summary["unlisted"] and summary["drafts"] is None


def test_snapshot_round_trips_at_expanded_limit_and_rejects_before_upload(monkeypatch, tmp_path):
    monkeypatch.setattr(sync, "EXPANDED_LIMIT", 29)
    files = {"uploads/a.txt": b"a" * 29}
    decoded = sync.decode(sync.encode(files))
    assert decoded == files and sync.digest(decoded) == sync.digest(files)
    with pytest.raises(HTTPException) as oversized:
        sync.upload(None, "", {"uploads/a.txt": b"a" * 30}, False, None)
    assert oversized.value.status_code == 413

    session = tmp_path / "sessions" / "a.json"
    session.parent.mkdir()
    session.write_bytes(b'{"id":"a","list":[1,2,3,4,5]}')
    assert session.stat().st_size <= 29
    with pytest.raises(HTTPException) as expanded:
        sync.capture(tmp_path)
    assert expanded.value.status_code == 413
