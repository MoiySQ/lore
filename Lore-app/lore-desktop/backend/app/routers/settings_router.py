"""设置路由：多 Provider 配置读写与连接测试。"""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..config import (
    DEFAULT_SYSTEM_PROMPT,
    CredentialUnavailable,
    load_settings,
    mutate_settings,
    new_provider_id,
)
from ..llm import chat_once
from .. import model_catalog
from .. import model_runtime
from ..scope import account_id
from ..models import ActiveRef, ProviderTestRequest, Settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


KEY_MASK = "********"


def _stored_api_key(provider_id: str, base_url: str, api_format: str) -> str:
    """已存提供商的 api_key；测试连接时输入框留空即回落到它。"""
    if not provider_id:
        return ""
    for provider in load_settings().get("providers") or []:
        if provider.get("id") == provider_id:
            if (str(provider.get("base_url") or "").strip().rstrip("/") != base_url.strip().rstrip("/")
                    or provider.get("api_format") != api_format):
                raise HTTPException(422, "接口地址或格式已更改，请输入该接口的 API Key。")
            return str(provider.get("api_key") or "")
    return ""


@router.get("")
def get_settings() -> dict[str, Any]:
    """api_key 不出后端：掩码 + has_key 便于判空；输入框回填用掩码展示。

    PUT 与 /test 本就认掩码与空串（留空保持原值），故明文只在写入与连接测试时
    经请求体进入。`default_system_prompt` 是只读元信息（后端唯一默认文案来源），
    不进 settings、不影响 PUT——前端「恢复默认」据此回填，避免跨端硬编码漂移。
    """
    return _public_settings(load_settings())


@router.post("/providers/{provider_id}/api-key")
def reveal_provider_api_key(provider_id: str) -> dict[str, Any]:
    """按用户明确操作读取单个已保存密钥，普通设置接口永远不返回明文。"""
    provider = next(
        (item for item in load_settings().get("providers") or [] if item.get("id") == provider_id),
        None,
    )
    if provider is None:
        raise HTTPException(404, "提供商不存在。")
    api_key = str(provider.get("api_key") or "")
    if not api_key:
        raise HTTPException(404, "该提供商尚未保存 API Key。")
    return {"api_key": api_key, "has_key": True}


def _public_settings(settings: dict[str, Any]) -> dict[str, Any]:
    return {
        "revision": settings.get("revision", 0),
        "providers": [
            {
                **{key: value for key, value in provider.items() if key not in {"credential_ref", "_legacy_key"}},
                "api_key": KEY_MASK if provider.get("api_key") else "",
                "has_key": bool(provider.get("api_key")),
            }
            for provider in settings.get("providers") or []
        ],
        "active": settings.get("active") or {"provider_id": "", "model": ""},
        "system_prompt": settings.get("system_prompt", ""),
        "default_system_prompt": DEFAULT_SYSTEM_PROMPT,
        "ai_setup_completed": settings.get("ai_setup_completed", False),
        "features": settings.get("features") or {},
    }


@router.put("")
def update_settings(payload: Settings) -> dict[str, Any]:
    incoming = payload.model_dump()
    submitted_providers = incoming.get("providers") or []
    # 只在显式带上 system_prompt 时改写：显式空串是合法值（清空），缺省则保持原值。
    set_prompt = "system_prompt" in payload.model_fields_set

    def apply(current: dict[str, Any]) -> dict[str, Any]:
        revision = current.get("revision", 0)
        if payload.expected_revision is not None and payload.expected_revision != revision:
            raise HTTPException(409, "模型设置已在其他位置更新。当前编辑内容已保留，请重新载入设置后核对。")
        existing = {
            provider.get("id"): provider for provider in current.get("providers") or []
        }
        providers: list[dict[str, Any]] = []
        for provider in submitted_providers:
            if not provider.get("id"):
                provider["id"] = new_provider_id()
            if not provider.get("created_at"):
                provider["created_at"] = time.time()
            # 掩码只能在原接口沿用，避免切换上游时跟着草稿转发旧密钥。
            submitted_key = str(provider.get("api_key") or "")
            if submitted_key in ("", KEY_MASK):
                previous = existing.get(provider["id"]) or {}
                same_url = (
                    str(previous.get("base_url") or "").strip().rstrip("/")
                    == str(provider.get("base_url") or "").strip().rstrip("/")
                )
                same_format = previous.get("api_format") == provider.get("api_format")
                provider["api_key"] = (previous.get("api_key") or "") if same_url and same_format else ""
                if same_url and same_format and previous.get("credential_ref"):
                    provider["credential_ref"] = previous["credential_ref"]
                if same_url and same_format and previous.get("credential_unavailable") and not previous.get("credential_ref"):
                    provider["_legacy_key"] = previous.get("_legacy_key", "")
            # `enabled` is the user's provider visibility choice. A newly created
            # provider stays enabled while it is being configured, even before its
            # credentials and model library are filled in. The UI only assigns it
            # as the active provider after those requirements have been checked.
            providers.append(provider)
        current["revision"] = revision + 1
        current["providers"] = providers
        current["active"] = incoming.get("active") or {}
        if "features" in payload.model_fields_set and payload.features is not None:
            current["features"] = payload.features.model_dump()
        if set_prompt:
            current["system_prompt"] = str(incoming.get("system_prompt") or "")
        return current

    # 读-改-写整体在 config 的锁内完成，并发保存不会互相覆盖
    try:
        updated = mutate_settings(apply)
    except CredentialUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    return {"ok": True, "settings": _public_settings(updated)}


@router.put("/active")
def update_active(payload: ActiveRef) -> dict[str, Any]:
    def apply(current: dict[str, Any]) -> dict[str, Any] | None:
        provider = next((item for item in current.get("providers", [])
                         if item.get("id") == payload.provider_id and item.get("enabled", True)), None)
        model = next((item for item in (provider or {}).get("models", [])
                      if item.get("name") == payload.model and item.get("enabled", True)), None)
        if model is None:
            raise HTTPException(409, "该模型当前不可用，请重新选择。")
        reasoning = model.get("reasoning") or {}
        if payload.reasoning_variant is not None and (
            not reasoning.get("enabled") or payload.reasoning_variant not in (reasoning.get("variants") or [])
        ):
            raise HTTPException(422, "该模型不支持此推理档位。")
        active = payload.model_dump()
        if current.get("active") == active:
            return None
        current["active"] = active
        current["revision"] = current.get("revision", 0) + 1
        return current

    try:
        updated = mutate_settings(apply)
    except CredentialUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    return {"ok": True, "settings": _public_settings(updated)}


@router.post("/onboarding")
def complete_onboarding() -> dict[str, bool]:
    """Record the first-run choice without enabling a provider or changing keys."""
    def apply(current: dict[str, Any]) -> dict[str, Any]:
        current["ai_setup_completed"] = True
        return current

    try:
        mutate_settings(apply)
    except CredentialUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    return {"ok": True}


@router.post("/models")
async def discover_models(payload: ProviderTestRequest) -> dict[str, Any]:
    try:
        url = model_catalog.endpoint(payload.base_url, payload.api_format)
    except model_catalog.CatalogError as exc:
        raise HTTPException(422, str(exc)) from None
    api_key = payload.api_key.strip()
    if api_key in ("", KEY_MASK):
        stored = next(
            (item for item in load_settings().get("providers", []) if item.get("id") == payload.provider_id),
            None,
        )
        if stored and stored.get("api_key"):
            try:
                same_endpoint = (
                    stored.get("api_format") == payload.api_format
                    and model_catalog.endpoint(stored.get("base_url", ""), payload.api_format) == url
                )
            except model_catalog.CatalogError:
                same_endpoint = False
            if not same_endpoint:
                raise HTTPException(422, "接口地址或格式已更改，请输入该接口的 API Key。")
            api_key = stored["api_key"]
        else:
            raise HTTPException(422, "请先填写 API Key。")
    try:
        result = await model_catalog.list_models(url, payload.api_format, api_key)
        for item in result.get("models") or []:
            if not isinstance(item, dict):
                continue
            profile = model_runtime.resolve_model_profile(
                {
                    "base_url": payload.base_url,
                    "api_format": payload.api_format,
                    "model": item.get("id", ""),
                    "api_key": api_key,
                }
            )
            item["family"] = profile.family
            item["preset"] = profile.as_dict()
        return result
    except model_catalog.CatalogError as exc:
        raise HTTPException(502, str(exc)) from None


@router.post("/test")
async def test_provider(payload: ProviderTestRequest) -> dict[str, Any]:
    api_key = payload.api_key or ""
    if not api_key or api_key == KEY_MASK:
        api_key = _stored_api_key(payload.provider_id, payload.base_url, payload.api_format)
    if not api_key:
        raise HTTPException(422, "缺少 API Key")
    provider = {
        "base_url": payload.base_url,
        "api_key": api_key,
        "api_format": payload.api_format,
        "model": payload.model,
    }
    started = time.perf_counter()
    try:
        probe = await model_runtime.probe_model(provider, chat_once, force=True)
    except Exception as exc:  # noqa: BLE001 - 上游错误统一转 502
        raise HTTPException(502, f"{type(exc).__name__}: {exc}") from None
    if not probe.get("ok"):
        raise HTTPException(502, f"{probe.get('error_type', 'ProviderError')}: {probe.get('error', '模型探测失败')}")
    profile = probe.get("profile") or model_runtime.resolve_model_profile(provider).as_dict()
    return {
        "ok": True,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "sample": "ok",
        "cached": bool(probe.get("cached")),
        "profile": profile,
    }
