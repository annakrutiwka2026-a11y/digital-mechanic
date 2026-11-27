"""Авторизация в Yandex AI Studio.

Локально — API-ключ (LLM_API_KEY). На стенде в Yandex Cloud ключей нет: контейнер работает от сервисного
аккаунта, а IAM-токен берётся из сервиса метаданных и обновляется до истечения срока.
"""
from __future__ import annotations

import threading
import time

import httpx

from app.config import settings

_METADATA = "http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token"
_lock = threading.Lock()
_token: tuple[str, float] | None = None


def _iam_token() -> str:
    global _token
    with _lock:
        if _token and _token[1] - time.time() > 300:
            return _token[0]
        r = httpx.get(_METADATA, headers={"Metadata-Flavor": "Google"}, timeout=3)
        r.raise_for_status()
        data = r.json()
        _token = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
        return _token[0]


def auth_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if settings.llm_folder_id:
        headers["x-folder-id"] = settings.llm_folder_id
    if settings.llm_api_key:
        if settings.llm_base_url.startswith("https://llm.api.cloud.yandex.net"):
            headers["Authorization"] = f"Api-Key {settings.llm_api_key}"
        else:
            headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    else:
        headers["Authorization"] = f"Bearer {_iam_token()}"
    return headers


def configured() -> bool:
    return bool(settings.llm_model) and (bool(settings.llm_api_key) or settings.llm_auth == "metadata")
