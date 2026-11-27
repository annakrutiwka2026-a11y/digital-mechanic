"""Шаг 1 описания процессов заказчика: механик фотографирует госномер, система находит ТС в парке.

Распознавание — Yandex Vision OCR, модель license-plates. Механик подтверждает найденное ТС выбором в списке.
"""
from __future__ import annotations

import base64
import json
import re

import httpx

from app.agent.auth import auth_headers
from app.fleet import get_fleet

OCR_URL = "https://ocr.api.cloud.yandex.net/ocr/v1/recognizeText"
_CYR2LAT = str.maketrans("АВЕКМНОРСТУХ", "ABEKMHOPCTYX")
_PLATE = re.compile(r"[A-Z]\d{3}[A-Z]{2}\d{2,3}")


def normalize(text: str) -> str:
    return re.sub(r"[\s\-·]", "", (text or "").upper().replace("Ё", "Е")).translate(_CYR2LAT)


def recognize(image: bytes, mime: str) -> list[str]:
    kind = "PNG" if "png" in mime else "JPEG"
    body = {"mimeType": kind, "languageCodes": ["ru", "en"], "model": "license-plates",
            "content": base64.b64encode(image).decode()}
    r = httpx.post(OCR_URL, headers=auth_headers(), json=body, timeout=30)
    r.raise_for_status()
    texts = re.findall(r'"text":\s*"([^"]*)"', json.dumps(r.json(), ensure_ascii=False))
    found: list[str] = []
    for t in texts:
        for m in _PLATE.findall(normalize(t)):
            if m not in found:
                found.append(m)
    return found


def _distance(a: str, b: str) -> int:
    if len(a) != len(b):
        return 99
    return sum(1 for x, y in zip(a, b) if x != y)


def match(plates: list[str]) -> list[dict]:
    """ТС парка по распознанным номерам: точное совпадение или отличие в одном знаке."""
    fleet = get_fleet()
    out = []
    for p in plates:
        for vid, v in fleet.vehicles.items():
            d = _distance(p, vid)
            if d <= 1:
                out.append({"vehicle_id": vid, "recognized": p, "exact": d == 0, "garage_no": v.get("garage_no"),
                            "model": v.get("model") or v.get("make"), "engine_model": v.get("engine_model")})
    out.sort(key=lambda x: not x["exact"])
    return out
