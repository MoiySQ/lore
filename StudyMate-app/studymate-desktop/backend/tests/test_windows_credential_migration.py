from __future__ import annotations

import json

import pytest

from app import config, windows_credentials
from app.routers.settings_router import get_settings


@pytest.fixture
def fake_vault(monkeypatch, tmp_path):
    values = {}
    monkeypatch.setattr(config, "scoped", lambda path: tmp_path / path.name)
    monkeypatch.setattr(config, "_use_windows_vault", lambda: True)
    monkeypatch.setattr(windows_credentials, "read", lambda ref: values.get(ref, ""))
    monkeypatch.setattr(windows_credentials, "delete", lambda ref: values.pop(ref, None))

    def write(key):
        reference = "StudyMate/model/" + f"{len(values) + 1:032x}"
        values[reference] = key
        return reference

    monkeypatch.setattr(windows_credentials, "write", write)
    return tmp_path / "settings.json", values


def test_migrates_and_masks_key(fake_vault):
    path, values = fake_vault
    settings = config.default_settings()
    settings["providers"][0]["api_key"] = "migration-only-fixture-secret"
    path.write_text(json.dumps(settings), encoding="utf-8")

    loaded = config.load_settings()["providers"][0]
    assert loaded["api_key"] == "migration-only-fixture-secret"
    persistent = json.loads(path.read_text(encoding="utf-8"))["providers"][0]
    assert "api_key" not in persistent
    assert values[persistent["credential_ref"]] == loaded["api_key"]
    assert "migration-only-fixture-secret" not in path.read_text(encoding="utf-8")
    public = get_settings()["providers"][0]
    assert public["api_key"] == "********" and "credential_ref" not in public


def test_failed_migration_preserves_the_original(fake_vault, monkeypatch):
    path, values = fake_vault
    settings = config.default_settings()
    settings["providers"][0]["api_key"] = "fixture-for-failed-migration"
    original = json.dumps(settings)
    path.write_text(original, encoding="utf-8")

    def unavailable(_):
        raise OSError("fixture vault unavailable")

    monkeypatch.setattr(windows_credentials, "write", unavailable)
    provider = config.load_settings()["providers"][0]
    assert provider["api_key"] == "" and provider["credential_unavailable"]
    assert path.read_text(encoding="utf-8") == original and not values
    public = get_settings()["providers"][0]
    assert public["credential_unavailable"] and "_legacy_key" not in public
