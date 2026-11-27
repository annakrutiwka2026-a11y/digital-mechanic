"""Клиент языковой модели по протоколу OpenAI Chat Completions (YandexGPT в AI Studio, GigaChat-совместимые
шлюзы, локальные vLLM/Ollama). Модель и адрес задаются в .env. Расход токенов считается на каждый запрос."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import date

import httpx

from app.config import settings


class LLMError(Exception):
    pass


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    seconds: float = 0.0
    embed_calls: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def cost_rub(self) -> float:
        return round(self.prompt_tokens / 1000 * settings.price_in_per_1k_rub
                     + self.completion_tokens / 1000 * settings.price_out_per_1k_rub, 4)

    def as_dict(self) -> dict:
        return {"prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
                "total_tokens": self.total, "llm_calls": self.calls, "llm_seconds": round(self.seconds, 2),
                "cost_rub": self.cost_rub()}


@dataclass
class _Budget:
    day: date = field(default_factory=date.today)
    used: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self, tokens: int) -> None:
        with self.lock:
            if self.day != date.today():
                self.day, self.used = date.today(), 0
            self.used += tokens

    def exhausted(self) -> bool:
        with self.lock:
            if self.day != date.today():
                return False
            return settings.public_demo and self.used >= settings.daily_token_limit


budget = _Budget()
_client: httpx.Client | None = None
_lock = threading.Lock()


def _http() -> httpx.Client:
    global _client
    with _lock:
        if _client is None:
            _client = httpx.Client(timeout=httpx.Timeout(60.0, connect=8.0))
        return _client


def chat(messages: list[dict], tools: list[dict] | None, usage: Usage, temperature: float = 0.1,
         max_tokens: int = 1500, tool_choice: str | None = None) -> dict:
    """Один вызов модели. Возвращает message из choices[0] (content и/или tool_calls)."""
    if not settings.llm_configured:
        raise LLMError("Языковая модель не настроена: задайте LLM_API_KEY и LLM_MODEL в .env")
    if budget.exhausted():
        raise LLMError("Суточный лимит токенов демо-стенда исчерпан")
    body: dict = {"model": settings.llm_model, "messages": messages, "temperature": temperature,
                  "max_tokens": max_tokens}
    if tools:
        body["tools"] = tools
        if tool_choice:
            body["tool_choice"] = tool_choice
    headers = {"Authorization": f"Api-Key {settings.llm_api_key}", "Content-Type": "application/json"}
    if settings.llm_folder_id:
        headers["x-folder-id"] = settings.llm_folder_id
    if not settings.llm_base_url.startswith("https://llm.api.cloud.yandex.net"):
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    last_err = None
    for attempt in range(3):
        t0 = time.time()
        try:
            r = _http().post(f"{settings.llm_base_url}/chat/completions", headers=headers, json=body)
        except httpx.HTTPError as e:
            last_err = f"сеть: {type(e).__name__}"
            time.sleep(1 + attempt)
            continue
        usage.seconds += time.time() - t0
        if r.status_code == 429 or r.status_code >= 500:
            last_err = f"HTTP {r.status_code}"
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        u = data.get("usage") or {}
        usage.prompt_tokens += int(u.get("prompt_tokens") or 0)
        usage.completion_tokens += int(u.get("completion_tokens") or 0)
        usage.calls += 1
        budget.take(int(u.get("total_tokens") or 0))
        msg = data["choices"][0]["message"]
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            if isinstance(fn.get("arguments"), dict):
                fn["arguments"] = json.dumps(fn["arguments"], ensure_ascii=False)
        return msg
    raise LLMError(f"Модель не ответила: {last_err}")
