"""Fetch model identifiers using the configured provider protocol."""
from __future__ import annotations

import asyncio
import os
from urllib.parse import urlsplit, urlunsplit

from .llm import _anthropic_headers, _bearer_headers, _raw_client, httpx


class CatalogError(ValueError):
    pass


def endpoint(base_url: str, api_format: str) -> str:
    try:
        parts = urlsplit(base_url.strip())
        _ = parts.port
        if (parts.scheme not in {"https", "http"} or not parts.hostname
                or parts.username is not None or parts.query or parts.fragment
                or any(char.isspace() for char in base_url.strip()) or "\\" in base_url):
            raise ValueError
    except ValueError:
        raise CatalogError("请填写有效的 HTTP 或 HTTPS 接口地址。") from None
    path = parts.path.rstrip("/")
    for suffix in ("/chat/completions", "/responses", "/messages", "/models"):
        if path.endswith(suffix):
            path = path.removesuffix(suffix)
            break
    if api_format in {"anthropic", "openai_responses"} and not path.endswith("/v1"):
        path += "/v1"
    return urlunsplit((parts.scheme, parts.netloc.lower(), path + "/models", "", ""))


async def list_models(url: str, api_format: str, api_key: str) -> dict:
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if os.getenv("STUDYMATE_ORIGIN") and not os.getenv("STUDYMATE_DESKTOP_TOKEN"):
        allowed = {value.strip().rstrip("/") for value in
                   os.getenv("STUDYMATE_MODEL_CATALOG_ORIGINS", "").split(",")}
        if origin not in allowed:
            raise CatalogError("此站点未启用该地址的模型拉取，请手动添加模型。")
    anthropic = api_format == "anthropic"
    provider = {"base_url": url, "api_key": api_key}
    headers = _anthropic_headers(provider) if anthropic else _bearer_headers(provider)
    models: dict[str, str] = {}
    params: dict[str, str] = {"limit": "1000"} if anthropic else {}
    seen_cursors: set[str] = set()
    truncated = False
    try:
        async with asyncio.timeout(15), _raw_client(provider) as client:
            for _ in range(5):
                response = await client.get(url, headers=headers, params=params, follow_redirects=False)
                if response.status_code in {401, 403}:
                    raise CatalogError("上游拒绝访问模型列表，请检查 API Key 和权限。")
                if response.status_code in {404, 405, 501}:
                    raise CatalogError("此接口未提供模型列表，请检查接口地址或手动添加模型。")
                if response.status_code == 429:
                    raise CatalogError("拉取过于频繁，请稍后再试。")
                if not response.is_success:
                    raise CatalogError(f"上游模型列表返回 HTTP {response.status_code}。")
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                    raise CatalogError("上游返回的模型列表格式无法识别。")
                for row in body["data"]:
                    if not isinstance(row, dict):
                        continue
                    name = row.get("id")
                    if isinstance(name, str) and 0 < len(name.strip()) <= 300:
                        label = row.get("display_name")
                        models.setdefault(name.strip(), label.strip()[:300] if isinstance(label, str) else "")
                if not anthropic or not body.get("has_more"):
                    break
                cursor = body.get("last_id")
                if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                    raise CatalogError("上游模型列表分页异常。")
                seen_cursors.add(cursor)
                params["after_id"] = cursor
            else:
                truncated = True
            return {
                "models": [{"id": name, "display_name": models[name]} for name in sorted(models, key=str.casefold)],
                "truncated": truncated,
            }
    except (TimeoutError, httpx.TimeoutException):
        raise CatalogError("获取模型列表超时，请稍后重试。") from None
    except httpx.HTTPError:
        raise CatalogError("暂时无法连接上游模型列表，请检查接口地址。") from None
