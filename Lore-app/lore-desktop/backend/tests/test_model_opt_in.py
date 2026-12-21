from __future__ import annotations

import copy

from app import config


def test_new_install_has_no_enabled_provider_or_model(client):
    settings = client.get("/api/settings").json()
    assert settings["ai_setup_completed"] is False
    assert not settings["active"]["provider_id"]
    assert all(not provider["enabled"] for provider in settings["providers"])
    assert all(provider["models"] == [] for provider in settings["providers"])
    assert config.get_active_provider() is None
    assert client.post("/api/settings/onboarding").status_code == 200
    assert client.get("/api/settings").json()["ai_setup_completed"] is True
    assert config.get_active_provider() is None


def test_old_untouched_presets_require_opt_in_but_configured_install_is_preserved():
    old = config.default_settings()
    old.pop("ai_setup_completed")
    old.pop("preset_models_cleaned")
    for provider in old["providers"]:
        provider["enabled"] = True
        provider["models"] = [config._default_model(config.PRESET_PROVIDERS[provider["id"]]["legacy_model"])]
    old["active"] = {"provider_id": "deepseek", "model": "deepseek-chat"}
    config.save_settings(copy.deepcopy(old))
    settings = config.load_settings()
    assert not settings["ai_setup_completed"]
    assert all(not provider["models"] for provider in settings["providers"])
    assert config.get_active_provider() is None
    old["providers"][0]["api_key"] = "fixture-only"
    config.save_settings(old)
    assert config.load_settings()["ai_setup_completed"] is True
    assert config.get_active_provider()["model"] == "deepseek-chat"


def test_disabled_model_is_not_used_by_default_or_session():
    settings = config.default_settings()
    settings["ai_setup_completed"] = True
    provider = settings["providers"][0]
    provider["enabled"] = True
    provider["models"] = [{**config._default_model("disabled-model"), "enabled": False}]
    settings["active"] = {"provider_id": provider["id"], "model": provider["models"][0]["name"]}
    config.save_settings(settings)
    assert config.get_active_provider() is None
    assert config.get_session_provider(settings["active"]) is None
    provider["models"].append({**provider["models"][0], "name": "enabled-model", "enabled": True})
    config.save_settings(settings)
    assert config.get_active_provider()["model"] == "enabled-model"
    assert config.get_session_provider(settings["active"]) is None


def test_saving_provider_does_not_erase_first_run_choice(client):
    client.post("/api/settings/onboarding")
    settings = client.get("/api/settings").json()
    settings.pop("ai_setup_completed")
    assert client.put("/api/settings", json=settings).status_code == 200
    assert client.get("/api/settings").json()["ai_setup_completed"] is True


def test_new_provider_keeps_enabled_state_before_credentials_are_entered():
    from app import config
    from app.models import Settings
    from app.routers import settings_router
    from app.scope import account_id

    token = account_id.set("local")
    try:
        settings = config.default_settings()
        config.save_settings(settings)
        settings = settings_router.get_settings()
    finally:
        account_id.reset(token)

    provider = {
        "id": "new-provider",
        "name": "新提供商",
        "kind": "custom",
        "preset_key": None,
        "base_url": "https://example.invalid/v1",
        "api_key": "",
        "api_format": "openai_chat",
        "models": [],
        "created_at": "2026-12-21T00:00:00Z",
        "enabled": True,
    }
    settings["providers"].append(provider)
    token = account_id.set("local")
    try:
        response = settings_router.update_settings(Settings.model_validate(settings))
    finally:
        account_id.reset(token)
    saved = next(item for item in response["settings"]["providers"] if item["id"] == provider["id"])
    assert saved["enabled"] is True


def test_connection_test_cannot_forward_a_saved_key_to_an_edited_endpoint(client):
    settings = config.default_settings()
    settings["providers"][0]["api_key"] = "fixture-private-key"
    config.save_settings(settings)
    response = client.post("/api/settings/test", json={
        "provider_id": "deepseek", "base_url": "https://different.example/v1",
        "api_key": "********", "api_format": "openai_chat", "model": "deepseek-chat",
    })
    assert response.status_code == 422
    assert "API Key" in response.json()["detail"]


def test_legacy_placeholder_cleanup_preserves_user_models_and_only_runs_once():
    settings = config.default_settings()
    settings.pop("preset_models_cleaned")
    unused, configured, customized, _ = settings["providers"]
    for provider in (unused, configured, customized):
        name = config.PRESET_PROVIDERS[provider["id"]]["legacy_model"]
        provider["models"] = [{**config._default_model(name), "enabled": False}]
    configured["api_key"] = "fixture-only"
    customized["models"][0]["display_name"] = "我的模型"
    config.save_settings(settings)

    saved = config.load_settings()
    assert saved["providers"][0]["models"] == []
    assert saved["providers"][1]["models"] == configured["models"]
    assert saved["providers"][2]["models"] == customized["models"]

    saved["providers"][0]["models"] = unused["models"]
    config.save_settings(saved)
    assert config.load_settings()["providers"][0]["models"] == unused["models"]
