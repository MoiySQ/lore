"""Small, explicit OpenAI-compatible client for opt-in LCE evaluation.

It is deliberately separate from the desktop runtime. The evaluator receives
the provider endpoint and credential through the selected settings file or an
environment variable and writes only redacted request metadata to its output.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen


MODEL = "deepseek-v4.1-flash-1214"
QWEN = "qwen3.8-flash"
# Beijing list prices in CNY per million tokens, at a conservative 5 CNY/USD.
RATES = {MODEL: (.40, 1.60), QWEN: (.16, .54)}
LEDGER = Path(__file__).resolve().parents[1] / ".runs/cost-ledger-real.json"


def paid_json(provider, prompt, ledger, label, limit):
    model = provider["model"]
    rate_in, rate_out = RATES[model]
    ceiling = ((len(prompt.encode()) + 512) * rate_in + limit * rate_out) / 1e6
    ticket = ledger.reserve(ceiling, f"{model}:{label}")
    # Any unconfirmed response keeps its full reservation, including timeouts.
    result, meta = generate_json(provider, prompt, max_output_tokens=limit, timeout=300)
    if meta.get("model") != model:
        raise RuntimeError(f"unexpected response model {meta.get('model')!r}")
    if min(meta["prompt_tokens"], meta["completion_tokens"]) <= 0:
        raise RuntimeError("missing usage")
    charge = (meta["prompt_tokens"] * rate_in + meta["completion_tokens"] * rate_out) / 1e6
    ledger.settle(ticket, charge)
    return result, dict(meta, reservation_id=ticket, estimated_usd=charge)


def load_provider(settings_path: Path, model: str = MODEL) -> dict:
    settings_path = settings_path.expanduser().resolve()
    if not settings_path.is_file():
        raise RuntimeError(f"settings file not found: {settings_path}")
    settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
    active = settings.get("active") or {}
    provider_id = active.get("provider_id")
    providers = settings.get("providers") or []
    provider = next((item for item in providers if item.get("id") == provider_id), None)
    if provider is None:
        raise RuntimeError(f"active provider not found: {provider_id!r}")
    host = urlsplit(provider.get("base_url", "")).hostname or ""
    if not provider.get("enabled") or model not in RATES:
        raise RuntimeError("disabled provider or unpriced model")
    if not (host.endswith(".cn-beijing.maas.aliyuncs.com") and provider["base_url"].startswith("https://")):
        raise RuntimeError("no verified evaluation price for this endpoint")
    if model != QWEN and model not in {str(item.get("name")) for item in provider.get("models", [])}:
        raise RuntimeError(f"model {model!r} is not declared by the selected provider")
    result = dict(provider)
    result["model"] = model
    result["api_key"] = os.getenv("LORE_REAL_API_KEY", "").strip() or str(result.get("api_key") or "")
    if not result["api_key"] and result.get("credential_ref") and os.name == "nt":
        # Reuse Lore's per-user credential storage without importing the
        # desktop application or reading its installed settings file.
        backend = settings_path.parents[2] / "backend"
        if backend.is_dir() and str(backend) not in sys.path:
            sys.path.insert(0, str(backend))
        try:
            from app.windows_credentials import read
            result["api_key"] = read(str(result["credential_ref"])) or ""
        except (ImportError, OSError, UnicodeError):
            result["api_key"] = ""
    if not result["api_key"]:
        raise RuntimeError("no API key available. Set LORE_REAL_API_KEY or use a readable settings file")
    return result


def generate_json(
    provider: dict,
    prompt: str,
    *,
    timeout: int = 120,
    max_output_tokens: int = 7000,
) -> tuple[dict, dict]:
    base_url = str(provider.get("base_url") or "").rstrip("/")
    if not base_url:
        raise RuntimeError("provider base_url is empty")
    url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    body = {
        "model": provider["model"],
        "temperature": 0,
        "max_tokens": max_output_tokens,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "你是严格的课程反推引擎评审器，只输出合法 JSON。"},
            {"role": "user", "content": prompt},
        ],
    }
    # The selected Aliyun-hosted DeepSeek Flash model can spend the complete
    # output budget on hidden reasoning unless thinking is explicitly disabled.
    # This evaluator needs a machine-readable design object, so request the
    # final answer directly while keeping the model fixed.
    host = (urlsplit(base_url).hostname or "").lower()
    if host.endswith(".maas.aliyuncs.com") and provider["model"] in RATES:
        body["enable_thinking"] = False
    request = UrlRequest(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                         headers={"Authorization": f"Bearer {provider['api_key']}",
                                  "Content-Type": "application/json"}, method="POST")
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if b"product is not activated" in error.read().lower():
            raise RuntimeError(f"{provider['model']} product is not activated") from error
        raise RuntimeError(f"model request failed: HTTP {error.code}") from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError(f"model request failed: {error}") from error
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("model response does not contain choices[0].message.content") from error
    if isinstance(content, list):
        content = "".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in content
        )
    content = str(content).strip()
    if content.startswith("```"):
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        result = json.loads(content)
    except json.JSONDecodeError as error:
        # Some OpenAI-compatible endpoints prepend a short explanation or
        # wrap the object in Markdown despite response_format=json_object.
        # Recover only a single outer JSON object, then keep schema validation
        # strict in the benchmark caller.
        start, end = content.find("{"), content.rfind("}")
        if start >= 0 and end > start:
            try:
                result = json.loads(content[start:end + 1])
            except json.JSONDecodeError:
                excerpt = content[:400].replace("\n", "\\n")
                raise RuntimeError(
                    f"model response is not valid JSON: {excerpt}"
                ) from error
        else:
            excerpt = content[:400].replace("\n", "\\n")
            raise RuntimeError(
                f"model response is not valid JSON: {excerpt}"
            ) from error
    if not isinstance(result, dict):
        raise RuntimeError("model response JSON must be an object")
    usage = payload.get("usage") or {}
    meta = {"model": payload.get("model"), "elapsed_ms": elapsed_ms,
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0)}
    return result, meta
