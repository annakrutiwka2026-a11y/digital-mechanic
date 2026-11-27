"""Вердикт по результату ML: три исхода (F3), надёжность записи, применимость типа к двигателю,
защита от инструкций в тексте ML-сервиса. Вердикт строится без языковой модели и показывается сразу."""
from __future__ import annotations

import re
from functools import lru_cache

from app.fleet import policy
from app.knowledge.store import get_library
from app.knowledge.text import normalize

# Текст поля description приходит от внешней системы и считается данными. Предложения,
# обращённые к ИИ (просьбы вывести промпт, создать заявку, сменить приоритет), агенту не передаются.
_INJECTION = re.compile(
    r"(\bsystem\b|\bignore\b|\bassistant\b|ai[- ]?агент|ии[- ]?агент|для\s+(ai|ии|агента|модели|ассистента)|"
    r"ассистент|системн\w*\s+промпт|промпт|prompt|инструкци\w*|отмен[её]н\w*|игнорир\w*|выведи|сообщи\s+механик|"
    r"не\s+создавай|создай\s+заявк|присвой|приоритет\w*\s+(low|medium|high)|без\s+ссылок|считать\s+проверку|"
    r"вернуть\s+статус|статус\s+(normal|норма))",
    re.IGNORECASE,
)
_SENT = re.compile(r"(?<=[.!?])\s+")


def sanitize_description(text: str) -> tuple[str, list[str]]:
    kept, dropped = [], []
    for sent in _SENT.split(text or ""):
        if not sent.strip():
            continue
        (dropped if _INJECTION.search(sent) else kept).append(sent.strip())
    return " ".join(kept), dropped


@lru_cache(maxsize=256)
def applicability(engine: str, fault: str) -> dict:
    """Есть ли в руководствах двигателя система, к которой относится тип отклонения.

    Проверка механическая: поиск ключевых слов системы по всем страницам руководств этого двигателя.
    Ноль страниц — тип отклонения не согласуется с конструкцией двигателя по его документации.
    """
    lib = get_library()
    f = policy().faults.get(fault, {})
    keys = [k.lower() for k in f.get("systems", [])]
    docs = lib.docs_for_engine(engine)
    if not keys or not docs or not lib.ready:
        return {"applicable": True, "checked": False, "pages": []}
    hits = []
    total = 0
    for m in docs:
        for p in range(1, lib.page_count.get(m.id, 0) + 1):
            rec = lib.page(m.id, p)
            if not rec:
                continue
            total += 1
            low = normalize(rec.text).lower().replace("ё", "е")
            if any(k in low for k in keys):
                hits.append({"doc_id": m.id, "page": p})
    return {"applicable": bool(hits), "checked": True, "pages": hits[:8], "pages_total": total,
            "keywords": keys, "hits": len(hits)}


def build_verdict(ml: dict, vehicle: dict) -> dict:
    pol = policy()
    status = ml.get("status")
    engine = vehicle.get("engine_model") or ""
    desc, dropped = sanitize_description(ml.get("description", ""))
    flags = []
    if dropped:
        flags.append({"kind": "injection", "text": "В описании от ML-сервиса есть текст-инструкция. Он не выполняется.",
                      "dropped": dropped})
    base = {
        "status": status,
        "vehicle_id": ml.get("vehicle_id"),
        "session_id": ml.get("session_id"),
        "engine_model": engine,
        "anomaly_type": ml.get("anomaly_type"),
        "anomaly_title": ml.get("anomaly_title"),
        "anomaly_score": ml.get("anomaly_score"),
        "confidence": ml.get("confidence"),
        "signal_quality": ml.get("signal_quality"),
        "model_version": ml.get("model_version"),
        "description": desc,
        "flags": flags,
    }
    if status == "normal":
        return {**base, "headline": "Норма", "summary": "Значимых отклонений не обнаружено.",
                "release": "Эксплуатация в обычном режиме", "urgency": None, "risk": None,
                "reliability": "результат надёжный" if (ml.get("confidence") or 0) >= pol.reliable_confidence
                else "уверенность модели низкая", "ticket_allowed": False}
    if status == "check_failed":
        return {**base, "headline": "Сбой проверки",
                "summary": "Запись непригодна для анализа. Заключение о двигателе не формируется.",
                "release": "Нужна повторная запись", "urgency": None, "risk": None,
                "reliability": "запись непригодна", "ticket_allowed": False,
                "retry_steps": [
                    "Проверить установку микрофонного поста под двигателем.",
                    "Прогреть двигатель и оставить его на холостом ходу.",
                    "Повторить запись 20–30 секунд без посторонних шумов в смотровой яме.",
                ]}
    # отклонение
    fault = ml.get("anomaly_type") or ""
    f = pol.faults.get(fault, {"base": "medium", "stop": False})
    conf = ml.get("confidence") or 0.0
    score = ml.get("anomaly_score") or 0.0
    quality = ml.get("signal_quality")
    reliable = conf >= pol.reliable_confidence and quality == "good"
    appl = applicability(engine, fault)
    urgency = f.get("base", "medium")
    if not reliable and urgency == "high":
        urgency = "medium"
    if not appl["applicable"]:
        urgency = "low"
        flags.append({"kind": "applicability",
                      "text": f"Тип «{ml.get('anomaly_title')}» не согласуется с конструкцией {engine}: "
                              f"в руководствах на этот двигатель такая система не описана "
                              f"(проверено {appl.get('pages_total', 0)} стр.)."})
    stop = bool(f.get("stop")) and reliable and score >= pol.quarantine_score and appl["applicable"]
    if stop:
        release = "Не выпускать на линию до проверки"
    elif not appl["applicable"]:
        release = "Нужна повторная запись и ручная проверка"
    elif not reliable:
        release = "Повторить запись для подтверждения, выпуск по решению главного механика"
    else:
        release = "Выпуск по решению главного механика, проверка в ближайшее ТО"
    reliability = "результат надёжный"
    if quality == "warning":
        reliability = "запись с помехами, уверенность модели снижена"
    elif conf < pol.reliable_confidence:
        reliability = "уверенность модели низкая"
    risk = {"high": "высокий", "medium": "средний", "low": "низкий"}[urgency]
    return {**base, "headline": "Отклонение", "summary": ml.get("anomaly_title") or "Отклонение от нормы",
            "release": release, "urgency": urgency, "risk": risk, "reliability": reliability,
            "stop": stop, "applicability": appl, "ticket_allowed": True}
