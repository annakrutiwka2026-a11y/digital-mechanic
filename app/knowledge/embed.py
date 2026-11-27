"""Векторы запросов и страниц через YandexGPT Embeddings (256 измерений)."""
from __future__ import annotations

import threading
from functools import lru_cache

import httpx
import numpy as np

from app.config import settings

_client: httpx.Client | None = None
_lock = threading.Lock()


def _http() -> httpx.Client:
    global _client
    with _lock:
        if _client is None:
            _client = httpx.Client(timeout=httpx.Timeout(8.0, connect=4.0))
        return _client


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Api-Key {settings.llm_api_key}",
        "x-folder-id": settings.llm_folder_id,
        "Content-Type": "application/json",
    }


def embed_text(text: str, model_uri: str) -> np.ndarray | None:
    if not (settings.llm_api_key and model_uri):
        return None
    r = _http().post(settings.embed_url, headers=_headers(), json={"modelUri": model_uri, "text": text[:6000]})
    r.raise_for_status()
    vec = np.asarray(r.json()["embedding"], dtype=np.float32)
    n = float(np.linalg.norm(vec)) or 1.0
    return vec / n


@lru_cache(maxsize=2048)
def _cached_query(text: str) -> tuple[float, ...] | None:
    vec = embed_text(text, settings.embed_query_model)
    return tuple(vec.tolist()) if vec is not None else None


def embed_query(text: str) -> np.ndarray | None:
    """Вектор запроса. Ошибка сети не роняет поиск: тогда работает только BM25."""
    try:
        cached = _cached_query(text.strip()[:2000])
    except Exception:
        return None
    return np.asarray(cached, dtype=np.float32) if cached else None
