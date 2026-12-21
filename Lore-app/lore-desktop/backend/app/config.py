"""运行时配置：当前多 Provider 设置从 settings.json 读取，环境变量可覆盖。

持久化结构只有当前协议：providers[]、active、system_prompt。
模型能力统一放在 modalities、reasoning、capabilities 中。旧格式不再进入
运行时，非法或过期设置会被隔离并重置为当前默认结构。
"""
from __future__ import annotations

from .scope import scoped, account_id
from . import windows_credentials

import contextlib
import copy
import logging
import json
import os
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent.parent
WEB_ROOT = BASE_DIR.parent
DATA_DIR = Path(os.getenv("LORE_DATA_DIR") or (WEB_ROOT / "data"))
SETTINGS_PATH = DATA_DIR / "settings.json"
SESSIONS_DIR = DATA_DIR / "sessions"
UPLOADS_DIR = DATA_DIR / "uploads"
PENDING_UPLOADS_DIR = UPLOADS_DIR / "pending"
def _skills_dir() -> Path:
    """角色规格目录。Lore 只从仓库根的 `preset/skills/**` 读取。

    内容一律现场读仓库根，不拷副本。目录不存在时仍返回该路径，
    让缺文件的报错指向唯一正确位置。
    """
    candidate = REPO_ROOT / "preset" / "skills"
    if candidate.is_dir():
        return candidate
    return candidate


SKILLS_DIR = _skills_dir()

API_FORMATS = ("openai_chat", "openai_responses", "anthropic")
INPUT_MODALITIES = ("text", "image", "video", "pdf")
# settings.json 的整文件读改写与 storage 同源问题（并发半写 / 崩溃截断会解析失败，
# 而 load_settings 几乎每个请求都调）：读、写、读-改-写都走这把可重入锁，写用
# 临时文件 + os.replace 原子替换。
_SETTINGS_LOCK = threading.RLock()
logger = logging.getLogger(__name__)


class CredentialUnavailable(OSError):
    """Windows would not save or verify a model credential."""


def _use_windows_vault() -> bool:
    return os.name == "nt" and account_id.get() == "local" and os.getenv("LORE_E2E_FIXTURE") != "1"


def _load_provider_keys(settings: dict) -> None:
    for provider in settings["providers"]:
        reference = provider.get("credential_ref")
        if not reference:
            continue
        try:
            provider["api_key"] = windows_credentials.read(reference) if _use_windows_vault() else ""
        except (OSError, UnicodeError):
            provider["api_key"] = ""
        if not provider["api_key"]:
            provider["credential_unavailable"] = True

PRESET_PROVIDERS: dict[str, dict[str, str]] = {
    "deepseek": {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "api_format": "openai_chat",
        "legacy_model": "deepseek-chat",
    },
    "siliconflow": {
        "name": "SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "api_format": "openai_chat",
        "legacy_model": "deepseek-ai/DeepSeek-V3",
    },
    "dashscope": {
        "name": "DashScope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_format": "openai_chat",
        "legacy_model": "qwen-plus",
    },
    "openai": {
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "api_format": "openai_chat",
        "legacy_model": "gpt-4o-mini",
    },
}

PERSONA_PROMPT = (
    "你是 Lore 自学系统的主教练（学习模式），坚持 learn with doing：讲清概念后引导学习者动手练习，"
    "用通俗的语言和具体的例子解释知识。开场先按学习者近期状态报告上次学到哪、这次建议学什么；"
    "每轮回复的最后一行都按「**下一步**：<谁做什么> —— <怎么触发>」的格式给出下一步，别让学生停在那儿等。"
)
DEFAULT_SYSTEM_PROMPT = PERSONA_PROMPT

DEFAULT_FEATURES: dict[str, Any] = {
    "project_command_execution": False,
    "web_container_runtime": False,
    # Keeps the legacy course generator as the default. When enabled, newly
    # created courses receive an independent LCE shadow plan for comparison.
    "lce_shadow_mode": False,
    "max_project_runtime_seconds": 300,
    "max_project_output_bytes": 20000,
    "max_active_project_processes": 1,
}


def new_provider_id() -> str:
    return uuid.uuid4().hex[:12]


def _preset_entry(preset_key: str) -> dict[str, Any]:
    preset = PRESET_PROVIDERS[preset_key]
    return {
        "id": preset_key,
        "name": preset["name"],
        "kind": "preset",
        "preset_key": preset_key,
        "base_url": preset["base_url"],
        "api_key": "",
        "api_format": preset["api_format"],
        "models": [],
        "created_at": time.time(),
        "enabled": False,
    }


def _default_model(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "display_name": "",
        "modalities": None,
        "context_window": None,
        "max_output_tokens": None,
        "reasoning": None,
        "capabilities": None,
        "enabled": True,
    }


def default_settings() -> dict[str, Any]:
    return {
        "providers": [_preset_entry(key) for key in PRESET_PROVIDERS],
        "active": {
            "provider_id": "",
            "model": "",
            "reasoning_variant": None,
        },
        "system_prompt": DEFAULT_SYSTEM_PROMPT,
        "ai_setup_completed": False,
        "preset_models_cleaned": True,
        "features": dict(DEFAULT_FEATURES),
    }


def ensure_dirs() -> None:
    scoped(DATA_DIR).mkdir(parents=True, exist_ok=True)
    scoped(SESSIONS_DIR).mkdir(parents=True, exist_ok=True)


def load_settings() -> dict[str, Any]:
    """读取当前设置；过期或损坏结构隔离后回落当前默认值。"""
    ensure_dirs()
    with _SETTINGS_LOCK:
        return _load_settings_locked()


def _load_settings_locked() -> dict[str, Any]:
    if not scoped(SETTINGS_PATH).exists():
        settings = default_settings()
        save_settings(settings)
        return settings

    try:
        raw = json.loads(scoped(SETTINGS_PATH).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        # 不静默覆盖：先把坏文件另存为证据，再回落默认（应用可用，原文件可人工恢复）
        return _reset_settings_to_defaults()
    if not isinstance(raw, dict):
        return _reset_settings_to_defaults()

    settings, shape_changed = _normalize_settings_shape(raw)
    if settings is None:
        # providers 等顶层字段形状不可用：隔离原文后回落默认
        return _reset_settings_to_defaults()
    if shape_changed:
        # 合法 JSON 但形状有坏项：隔离原文，写回收敛后的版本（合法项不丢）
        _backup_settings_file()
    pending_keys = _use_windows_vault() and any(p.get("api_key") for p in settings["providers"])
    _load_provider_keys(settings)
    changed = shape_changed or pending_keys

    settings.setdefault("providers", [])
    settings.setdefault("active", {})
    settings.setdefault("system_prompt", DEFAULT_SYSTEM_PROMPT)
    settings.setdefault("features", dict(DEFAULT_FEATURES))
    settings["features"] = _normalize_features(settings.get("features"))
    if "ai_setup_completed" not in settings:
        # Older installations could have an active preset with no explicit opt-in.
        untouched = all(_untouched_preset(provider) for provider in settings["providers"])
        settings["ai_setup_completed"] = not untouched
        if untouched:
            for provider in settings["providers"]:
                provider["enabled"] = False
                for model in provider.get("models", []):
                    model["enabled"] = False
            settings["active"] = {"provider_id": "", "model": "", "reasoning_variant": None}
        changed = True
    if not settings.get("preset_models_cleaned"):
        active_id = settings["active"].get("provider_id")
        for provider in settings["providers"]:
            models = provider.get("models") or []
            if (provider.get("enabled") is False and provider.get("id") != active_id and models
                    and _untouched_preset(provider) and not models[0].get("enabled", True)):
                provider["models"] = []
        settings["preset_models_cleaned"] = True
        changed = True
    if changed:
        try:
            save_settings(settings)
        except CredentialUnavailable:
            logger.warning("Windows Credential Manager is unavailable. Settings were not persisted.")
            for provider in settings["providers"]:
                if pending_keys and provider.get("api_key"):
                    provider["api_key"] = ""
                    provider["credential_unavailable"] = True
    return settings


def _normalize_features(value: Any) -> dict[str, Any]:
    """收敛实验能力设置，保留旧配置可读性并限制资源上限。"""
    raw = value if isinstance(value, dict) else {}
    result = dict(DEFAULT_FEATURES)
    for key in ("project_command_execution", "web_container_runtime"):
        if key in raw:
            result[key] = bool(raw[key])
    for key, minimum, maximum in (
        ("max_project_runtime_seconds", 30, 3600),
        ("max_project_output_bytes", 1024, 200000),
        ("max_active_project_processes", 1, 8),
    ):
        try:
            number = int(raw.get(key, result[key]))
        except (TypeError, ValueError):
            number = result[key]
        result[key] = max(minimum, min(maximum, number))
    return result


def _untouched_preset(provider: dict[str, Any]) -> bool:
    preset = PRESET_PROVIDERS.get(str(provider.get("id", "")))
    if not preset or provider.get("kind") != "preset":
        return False
    if any(provider.get(key) != preset[key] for key in ("name", "base_url", "api_format")):
        return False
    if any(provider.get(key) for key in ("api_key", "credential_ref", "credential_unavailable")):
        return False
    models = provider.get("models") or []
    if not models:
        return True
    legacy = _default_model(preset["legacy_model"])
    return models == [legacy] or models == [{**legacy, "enabled": False}]


def _normalize_settings_shape(
    settings: dict[str, Any],
) -> tuple[dict[str, Any] | None, bool]:
    """把「合法 JSON 但字段形状不对」的设置收敛成可用形状。

    providers 非 list（且非缺省/None）视为顶层不可用，返回 None 交由调用方隔离原文后
    回落默认；是 list 时非 dict 项、非 list 的 models 逐项剔除/置空，**合法 provider 原样
    保留**——不因单个坏项丢掉整份可恢复配置。返回 (settings|None, 是否有改动)。
    """
    changed = False
    if "providers" not in settings:
        return None, False
    providers = settings.get("providers")
    if not isinstance(providers, list):
        return None, False
    clean_providers: list[dict[str, Any]] = []
    for provider in providers:
        if not isinstance(provider, dict):
            changed = True
            continue
        models = provider.get("models")
        if models is not None and not isinstance(models, list):
            provider = {**provider, "models": []}
            changed = True
        if any(
            isinstance(model, dict) and ("vision" in model or "thinking" in model)
            for model in (models or [])
        ):
            return None, False
        clean_providers.append(provider)
    if len(clean_providers) != len(providers):
        changed = True
    active = settings.get("active")
    if active is None:
        active = {}
    elif not isinstance(active, dict):
        active = {}
        changed = True
    if "thinking" in active:
        return None, False
    prompt = settings.get("system_prompt")
    if prompt is None:
        prompt = DEFAULT_SYSTEM_PROMPT
    elif not isinstance(prompt, str):
        prompt = DEFAULT_SYSTEM_PROMPT
        changed = True
    normalized = dict(settings)
    normalized["providers"] = clean_providers
    normalized["active"] = active
    normalized["system_prompt"] = prompt
    return normalized, changed


def _reset_settings_to_defaults() -> dict[str, Any]:
    _backup_settings_file()
    settings = default_settings()
    save_settings(settings)
    return settings


def _backup_settings_file() -> Path:
    """把当前 settings.json 复制为 `settings.json.corrupt-<时间>-<pid>` 作为证据。

    只复制不删除：调用方随后的写入会覆盖原文件，而证据原件已留存。复制失败直接抛
    （宁可让调用方看到可控错误，也不覆盖唯一证据）。
    """
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = scoped(SETTINGS_PATH).with_name(f"{scoped(SETTINGS_PATH).name}.corrupt-{stamp}-{os.getpid()}")
    candidate = base
    suffix = 0
    while candidate.exists():
        suffix += 1
        candidate = base.with_name(f"{base.name}-{suffix}")
    if _use_windows_vault():
        # Do not duplicate recognizable plaintext credentials in a settings backup.
        source = scoped(SETTINGS_PATH)
        try:
            original = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            # Preserve the only copy under its existing recovery name.
            source.rename(candidate)
            return candidate
        def scrub(value):
            if isinstance(value, dict):
                return {key: scrub(item) for key, item in value.items() if key != "api_key"}
            if isinstance(value, list):
                return [scrub(item) for item in value]
            return value
        candidate.write_text(json.dumps(scrub(original), ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        shutil.copy2(scoped(SETTINGS_PATH), candidate)
    return candidate


def mutate_settings(
    mutator: Callable[[dict[str, Any]], dict[str, Any] | None]
) -> dict[str, Any]:
    """锁内完成读-改-写：并发 PUT / 迁移不会互相覆盖。mutator 返回 None 表示不改。"""
    with _SETTINGS_LOCK:
        current = _load_settings_locked()
        updated = mutator(current)
        if updated is None:
            return current
        save_settings(updated)
        return updated


def save_settings(settings: dict[str, Any]) -> None:
    """原子写：同目录临时文件 + os.replace；失败原样抛出，不吞 OSError。"""
    ensure_dirs()
    with _SETTINGS_LOCK:
        path = scoped(SETTINGS_PATH)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        persistent = copy.deepcopy(settings)
        use_vault = _use_windows_vault()
        old_references = set()
        if use_vault and path.is_file():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                old_references = {
                    p["credential_ref"] for p in old.get("providers", [])
                    if isinstance(p, dict) and windows_credentials.valid_reference(p.get("credential_ref"))
                }
            except (OSError, AttributeError, TypeError, ValueError):
                pass
        created: set[str] = set()
        committed = False
        try:
            for provider in persistent.get("providers", []):
                provider.pop("credential_unavailable", None)
                if not use_vault:
                    continue
                key = provider.pop("api_key", "")
                provider.pop("_legacy_key", None)
                reference = provider.get("credential_ref")
                if key:
                    try:
                        if not reference or windows_credentials.read(reference) != key:
                            reference = windows_credentials.write(key)
                            created.add(reference)
                        provider["credential_ref"] = reference
                    except (OSError, UnicodeError) as exc:
                        raise CredentialUnavailable("Windows 凭据管理器暂时无法保存模型密钥。") from exc
                elif not windows_credentials.valid_reference(reference):
                    provider.pop("credential_ref", None)
            tmp.write_text(json.dumps(persistent, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
            committed = True
            references = {p.get("credential_ref") for p in persistent.get("providers", [])}
            for reference in old_references - references:
                with contextlib.suppress(OSError):
                    windows_credentials.delete(reference)
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            if not committed:
                for reference in created:
                    with contextlib.suppress(OSError):
                        windows_credentials.delete(reference)


def _model_field(entries: list[dict[str, Any]], model: str, key: str, default: Any) -> Any:
    for item in entries:
        if item.get("name") == model and key in item:
            return item.get(key)
    return default


def _model_reasoning_variant(
    reasoning: Any,
    active_variant: str,
) -> str:
    """当前生效推理档位：active.reasoning_variant 优先，未指定时回落模型默认档位。

    **不在这里把 `off` 类取值抹成空串**：显式选的"关"与"没选"是两回事——抹空会让下游
    回落成模型默认档（默认可能是 high），等于用户选了关却开了思考。开关语义统一由
    `llm._reasoning_request()` 归一化（2026-10-04）。
    """
    if not isinstance(reasoning, dict) or not reasoning.get("enabled"):
        return ""
    variants = reasoning.get("variants")
    if not isinstance(variants, list) or not variants:
        return ""
    return str(active_variant).strip() or str(reasoning.get("default_variant") or "")


def _compose_provider(provider: dict[str, Any], model: str, variant: str) -> dict[str, Any]:
    """把提供商条目 + 生效模型 + 档位组装成调用方使用的 provider 字典。"""
    entries = provider.get("models") or []
    modalities = _model_field(entries, model, "modalities", None)
    return {
        **provider,
        "model": model,
        "modalities": modalities,
        "max_output_tokens": _model_field(entries, model, "max_output_tokens", None),
        "context_window": _model_field(entries, model, "context_window", None),
        "reasoning": _model_field(entries, model, "reasoning", None),
        "reasoning_variant": variant,
        # 工具调用默认对所有模型开启（2026-10-04）；capabilities 保留落盘/展示
        "capabilities": _model_field(entries, model, "capabilities", None),
        "base_url": str(provider.get("base_url") or "") if account_id.get() else os.getenv("LLM_BASE_URL", str(provider.get("base_url") or "")),
        "api_key": str(provider.get("api_key") or "") if account_id.get() else os.getenv("LLM_API_KEY", str(provider.get("api_key") or "")),
    }


def get_session_provider(active: dict[str, Any] | None) -> dict[str, Any] | None:
    """会话绑定的模型三元组 → provider 字典（2026-10-04 拍板：模型/档位按会话持久化）。

    只在绑定**完全可用**时生效：提供商存在且启用、该模型仍在该提供商的模型表里。
    任何一处对不上（提供商被删 / 被停用 / 模型被移除）都返回 None，由调用方回落到当前
    默认模型——不猜测、不"就近取一个"。
    """
    if not isinstance(active, dict):
        return None
    provider_id = str(active.get("provider_id") or "")
    model = str(active.get("model") or "")
    if not provider_id or not model:
        return None
    settings = load_settings()
    provider = next(
        (item for item in (settings.get("providers") or []) if item.get("id") == provider_id),
        None,
    )
    if provider is None or not provider.get("enabled", True):
        return None
    entries = provider.get("models") or []
    if not any(item.get("name") == model and item.get("enabled", True) for item in entries):
        return None
    reasoning = _model_field(entries, model, "reasoning", None)
    variant = _model_reasoning_variant(reasoning, str(active.get("reasoning_variant") or ""))
    return _compose_provider(provider, model, variant)


def get_active_provider() -> dict[str, Any] | None:
    """当前生效 provider 字典（含 model 与模态 / 最大输出 / 推理档位）。

    环境变量 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 覆盖对应字段，
    优先级最高、不写盘；无 providers、active 指向不存在或该提供商已停用时返回 None。
    """
    settings = load_settings()
    providers = settings.get("providers") or []
    active = settings.get("active") or {}
    provider = next(
        (item for item in providers if item.get("id") == active.get("provider_id")),
        None,
    )
    if provider is None or not provider.get("enabled", True):
        return None

    entries = provider.get("models") or []
    usable = [item for item in entries if item.get("enabled", True)]
    if not usable:
        return None
    model = str(active.get("model") or "")
    if not account_id.get() and os.getenv("LLM_MODEL"):
        model = os.environ["LLM_MODEL"]
    exists = any(item.get("name") == model for item in entries)
    if not exists:
        model = str(usable[0].get("name") or "")
    elif usable and not any(item.get("name") == model for item in usable):
        # 当前模型被停用：回落到该提供商第一个可用模型
        model = str(usable[0].get("name") or "")

    reasoning = _model_field(entries, model, "reasoning", None)
    variant = _model_reasoning_variant(reasoning, str(active.get("reasoning_variant") or ""))
    return _compose_provider(provider, model, variant)
