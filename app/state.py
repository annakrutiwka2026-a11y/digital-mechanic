"""Общее хранилище заявок и журнала для всех экземпляров стенда: закрытый бакет Object Storage.

Каждая запись — отдельный объект JSON (без гонок при дописывании). Ключи журнала начинаются с обратной метки
времени, поэтому список бакета отдаёт свежие записи первыми. Доступ — от сервисного аккаунта контейнера
(IAM-токен из сервиса метаданных). Если STATE_BUCKET не задан, приложение работает с локальной SQLite.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import httpx

from app.agent.auth import _iam_token

BUCKET = os.environ.get("STATE_BUCKET", "").strip()
ENDPOINT = "https://storage.yandexcloud.net"
_client = httpx.Client(timeout=httpx.Timeout(8.0, connect=4.0))


def enabled() -> bool:
    return bool(BUCKET)


def _headers(extra: dict | None = None) -> dict:
    h = {"X-YaCloud-SubjectToken": _iam_token()}
    if extra:
        h.update(extra)
    return h


def put(key: str, obj: dict) -> None:
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    r = _client.put(f"{ENDPOINT}/{BUCKET}/{quote(key)}", content=body,
                    headers=_headers({"Content-Type": "application/json; charset=utf-8"}))
    r.raise_for_status()


def _get(key: str) -> dict | None:
    r = _client.get(f"{ENDPOINT}/{BUCKET}/{quote(key)}", headers=_headers())
    return r.json() if r.status_code == 200 else None


def list_keys(prefix: str, limit: int = 50) -> list[str]:
    r = _client.get(f"{ENDPOINT}/{BUCKET}", params={"list-type": "2", "prefix": prefix, "max-keys": str(limit)},
                    headers=_headers())
    r.raise_for_status()
    return re.findall(r"<Key>([^<]+)</Key>", r.text)


def read_many(keys: list[str]) -> list[dict]:
    if not keys:
        return []
    with ThreadPoolExecutor(8) as ex:
        return [x for x in ex.map(_get, keys) if x]


def journal_key() -> str:
    inverted = 10**13 - int(time.time() * 1000)
    return f"journal/{inverted:013d}-{secrets.token_hex(3)}.json"


def ticket_key(vehicle_id: str, ticket_id: str) -> str:
    return f"tickets/{vehicle_id}/{int(time.time() * 1000)}-{ticket_id}.json"
