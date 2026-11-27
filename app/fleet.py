"""Парк: карточки ТС и история проверок из vehicles.json (ML-сервис списка машин не отдаёт), сводка по парку."""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.config import settings


@dataclass(frozen=True)
class Policy:
    reliable_confidence: float
    quarantine_score: float
    faults: dict


@lru_cache(maxsize=1)
def policy() -> Policy:
    data = yaml.safe_load((settings.config_dir / "risk_policy.yaml").read_text(encoding="utf-8"))
    t = data["thresholds"]
    return Policy(float(t["reliable_confidence"]), float(t["quarantine_score"]), data["faults"])


class Fleet:
    def __init__(self, path: Path | None = None):
        path = path or settings.data_dir / "fleet" / "vehicles.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.synthetic = bool(data.get("synthetic"))
        self.vehicles = {v["vehicle_id"]: v for v in data["vehicles"]}
        types = json.loads((settings.data_dir / "fleet" / "fault_types.json").read_text(encoding="utf-8"))
        self.fault_titles = {t["code"]: t["title"] for t in types}

    def list(self) -> list[dict]:
        return [self.card(v) for v in self.vehicles.values()]

    @staticmethod
    def card(v: dict) -> dict:
        last = v["sessions"][-1] if v["sessions"] else None
        return {
            "vehicle_id": v["vehicle_id"],
            "garage_no": v.get("garage_no"),
            "make": v.get("make"),
            "model": v.get("model"),
            "vehicle_type": v.get("vehicle_type"),
            "engine_model": v.get("engine_model"),
            "fuel": v.get("fuel"),
            "sessions": [
                {"session_id": s["session_id"], "checked_at": s.get("checked_at"), "status": s["status"]}
                for s in v["sessions"]
            ],
            "last_session_id": last["session_id"] if last else None,
        }

    def get(self, vehicle_id: str) -> dict | None:
        return self.vehicles.get(vehicle_id)

    def history(self, vehicle_id: str, until_session: str | None = None) -> list[dict]:
        """Проверки ТС по времени, от ранней к поздней, до выбранной проверки включительно."""
        v = self.get(vehicle_id)
        if not v:
            return []
        out = []
        for s in v["sessions"]:
            out.append(s)
            if until_session and s["session_id"] == until_session:
                break
        return out


def trend(history: list[dict]) -> dict:
    """Динамика anomaly_score по последним 3–5 проверкам (B2). Сбой записи в тренд не входит."""
    pts = [(s["session_id"], s.get("checked_at"), s["anomaly_score"]) for s in history[-5:]
           if s.get("anomaly_score") is not None]
    if len(pts) < 2:
        return {"points": pts, "direction": "мало данных", "delta": None, "series": ""}
    vals = [p[2] for p in pts]
    first, prev, last = vals[0], vals[-2], vals[-1]
    delta = round(last - first, 2)
    series = " → ".join(f"{v:.2f}".replace(".", ",") for v in vals)
    if last >= prev + 0.05 and last >= first + 0.15:
        direction = "рост"
    elif last >= 0.5 and prev >= 0.5:
        direction = "отклонение повторяется"
    elif last <= prev - 0.15 and max(vals[:-1]) >= 0.5:
        direction = "снижение после отклонения"
    elif last <= prev - 0.15:
        direction = "снижение"
    elif max(vals) - min(vals) < 0.15:
        direction = "без существенных изменений"
    else:
        direction = "колебания"
    return {"points": pts, "direction": direction, "delta": delta, "series": series}


def classify(last: dict, hist: list[dict]) -> dict:
    """Статус машины для главного механика: норма, требует внимания, карантин (B3)."""
    pol = policy()
    tr = trend(hist)
    status = last["status"]
    reason = ""
    level = "норма"
    priority = 0.0
    if status == "check_failed":
        level, reason, priority = "требует внимания", "Сбой записи, нужна повторная проверка", 1.0
    elif status == "anomaly":
        f = pol.faults.get(last.get("anomaly_type") or "", {})
        conf = last.get("confidence") or 0
        score = last.get("anomaly_score") or 0
        reliable = conf >= pol.reliable_confidence and last.get("signal_quality") == "good"
        priority = {"high": 3, "medium": 2, "low": 1}.get(f.get("base", "medium"), 2) + score * conf
        if f.get("stop") and reliable and score >= pol.quarantine_score:
            level = "карантин"
            reason = f"{last.get('anomaly_title')}, не выпускать на линию до проверки"
            priority += 3
        else:
            level = "требует внимания"
            reason = last.get("anomaly_title") or "отклонение"
            if not reliable:
                reason += ", результат требует подтверждения повторной записью"
    if tr["direction"] in ("рост", "отклонение повторяется") and level != "карантин":
        if level == "норма":
            level = "требует внимания"
            reason = "Рост оценки отклонения по последним проверкам"
        priority += 0.5
    return {"level": level, "reason": reason, "priority": round(priority, 3), "trend": tr}


_fleet: Fleet | None = None
_lock = threading.Lock()


def get_fleet() -> Fleet:
    global _fleet
    with _lock:
        if _fleet is None:
            _fleet = Fleet()
        return _fleet
