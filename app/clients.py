"""HTTP-клиенты внешних сервисов «НейроДВС» по контракту раздела 5 ТЗ. Адреса берутся из .env (F6)."""
from __future__ import annotations

from typing import Any

import httpx

from app.config import settings


class ServiceError(Exception):
    def __init__(self, service: str, status: int | None, detail: str):
        super().__init__(f"{service}: {status} {detail}")
        self.service, self.status, self.detail = service, status, detail


def _post(base: str, path: str, payload: dict, service: str) -> tuple[int, Any]:
    try:
        r = httpx.post(f"{base}{path}", json=payload, timeout=settings.http_timeout)
    except httpx.HTTPError as e:
        raise ServiceError(service, None, f"сервис недоступен ({type(e).__name__})") from e
    try:
        body = r.json()
    except ValueError:
        body = {"detail": r.text[:300]}
    if r.status_code >= 400:
        detail = body.get("detail") if isinstance(body, dict) else str(body)
        raise ServiceError(service, r.status_code, _human(str(detail)[:500]))
    return r.status_code, body


_MESSAGES = {
    "vehicle_id not found": "ТС нет в сервисе",
    "session_id not found for this vehicle_id": "у этого ТС нет такой проверки",
}


def _human(detail: str) -> str:
    return _MESSAGES.get(detail.strip(), detail)


def diagnose(vehicle_id: str, session_id: str) -> dict:
    """POST /diagnose → результат проверки: status, anomaly_type, anomaly_score, confidence, signal_quality…"""
    _, body = _post(settings.mock_ml_url, "/diagnose", {"vehicle_id": vehicle_id, "session_id": session_id}, "ML")
    return body


def create_ticket(ticket: dict) -> dict:
    """POST /tickets → {"ticket_id": "TKT-0001", "status": "created"}."""
    _, body = _post(settings.mock_toir_url, "/tickets", ticket, "ТОиР")
    return body


def health() -> dict:
    out = {}
    for name, base in (("ml", settings.mock_ml_url), ("toir", settings.mock_toir_url)):
        try:
            r = httpx.get(f"{base}/health", timeout=3)
            out[name] = r.status_code == 200
        except httpx.HTTPError:
            out[name] = False
    return out
