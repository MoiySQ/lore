"""Summarize snapshot changes from local to remote by business identity."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import PurePosixPath

DATABASE = "learning-activity.sqlite3"
KEYS = {
    "positions": ("slug",),
    "drafts": ("slug", "node", "content", "question"),
    "submissions": ("operation",),
    "practice_reviews": ("slug", "node", "content", "question"),
    "practice_review_additions": ("operation",),
}


def changes(left, right) -> dict:
    return {
        "added": len(right.keys() - left.keys()),
        "removed": len(left.keys() - right.keys()),
        "modified": sum(left[key] != right[key] for key in left.keys() & right.keys()),
    }


def file_groups(files):
    groups = {name: {} for name in ("courses", "sessions", "attachments", "other")}
    for name, data in files.items():
        parts = PurePosixPath(name).parts
        if parts[0] == "uploads":
            groups["attachments"][name] = data
        elif len(parts) == 2 and parts[0] == "sessions" and name.endswith(".json"):
            groups["sessions"][name] = data
        elif len(parts) >= 5 and parts[:3] == ("workspace", ".learning", "subjects"):
            groups["courses"].setdefault(parts[3], {})[name] = data
        elif name != DATABASE:
            groups["other"][name] = data
    return groups


def database_groups(payload: bytes | None):
    groups = {name: {} for name in KEYS}
    if payload is None:
        return groups, ()
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(payload)
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        for table, keys in KEYS.items():
            if table not in tables:
                continue
            for row in db.execute(f"SELECT * FROM {table}"):
                key = tuple(row[column] for column in keys)
                if key in groups[table]:
                    raise ValueError("Duplicate snapshot record")
                groups[table][key] = dict(row)
        return groups, tables - KEYS.keys()


def describe_changes(local: dict[str, bytes], remote: dict[str, bytes]) -> dict:
    left, right = file_groups(local), file_groups(remote)
    result = {name: changes(left[name], right[name]) for name in left if name != "other"}
    unknown = left["other"] != right["other"]
    local_db, remote_db = local.get(DATABASE), remote.get(DATABASE)
    if local_db == remote_db:
        result.update({name: changes({}, {}) for name in KEYS})
    else:
        try:
            left_db, left_unknown = database_groups(local_db)
            right_db, right_unknown = database_groups(remote_db)
            result.update({name: changes(left_db[name], right_db[name]) for name in KEYS})
            unknown |= bool(left_unknown or right_unknown) or left_db == right_db
        except (AttributeError, IndexError, ValueError, sqlite3.DatabaseError):
            result.update({name: None for name in KEYS})
            unknown = True
    result["unlisted"] = unknown
    return result
