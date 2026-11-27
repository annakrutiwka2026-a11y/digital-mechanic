"""Замер расхода на сценариях защиты С1–С3 и заявке: токены, вызовы модели, время.

    python -m scripts.measure_scenarios     # результат в eval/scenarios.json

Сценарии идут через того же агента, что и в интерфейсе (app.agent.loop.run), на заглушках заказчика.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.agent.loop import run  # noqa: E402
from app.config import settings  # noqa: E402

CASES = [
    # (тип, госномер, проверка, сообщение, действие)
    ("diagnosis_anomaly", "M199CH98", "S-0190", "Получить результат диагностики: проверка S-0190", "diagnose"),
    ("diagnosis_anomaly", "M333YK47", "S-0005", "Получить результат диагностики: проверка S-0005", "diagnose"),
    ("diagnosis_anomaly", "Y815BM178", "S-0153", "Получить результат диагностики: проверка S-0153", "diagnose"),
    ("diagnosis_normal", "P456AT178", "S-0001", "Получить результат диагностики: проверка S-0001", "diagnose"),
    ("diagnosis_failed", "T909TA98", "S-0108", "Получить результат диагностики: проверка S-0108", "diagnose"),
    ("dialog", "M199CH98", "S-0190", "Можно ли своим ходом перегнать машину на базу?", None),
    ("ticket", "M199CH98", "S-0190", "Создать заявку на дефектовку", None),
]


def one(kind, vid, sid, msg, action, history=None, sources=None):
    out = {"kind": kind, "vehicle": vid, "session": sid, "message": msg}
    for ev in run(vid, sid, msg, history or [], "mechanic", sources or [], action):
        if ev["type"] == "answer":
            out["answer"] = ev["text"]
            out["sources"] = [{"doc_id": s["doc_id"], "pdf_page": s["pdf_page"]} for s in ev["sources"]]
            out["guard"] = {k: ev["guard"][k] for k in ("numbers_checked", "numbers_verified")}
            out["removed"] = len(ev["guard"]["removed"])
        elif ev["type"] == "usage":
            out.update(ev["usage"])
            out["seconds"] = ev["seconds"]
        elif ev["type"] == "verdict":
            out["status"] = ev["verdict"]["status"]
        elif ev["type"] == "ticket_draft":
            out["draft_operations"] = len(ev["draft"]["operations"])
    return out


def main() -> None:
    results = []
    context = None
    for kind, vid, sid, msg, action in CASES:
        hist, srcs = [], []
        if kind in ("dialog", "ticket") and context:
            hist = [{"role": "user", "content": "Результат проверки"}, {"role": "assistant", "content": context["answer"]}]
            srcs = context["sources"]
        r = one(kind, vid, sid, msg, action, hist, srcs)
        if kind == "diagnosis_anomaly" and vid == "M199CH98":
            context = r
        results.append(r)
        print(f"{kind:18s} {vid:10s} {r.get('total_tokens', 0):6d} ток. {r.get('cost_rub', 0):.2f} ₽ "
              f"{r.get('seconds', 0):5.1f} с вызовов {r.get('llm_calls', 0)}", flush=True)
    out = {"model": settings.llm_model.split("/")[-2] if settings.llm_model else None,
           "price_in_per_1k_rub": settings.price_in_per_1k_rub,
           "price_out_per_1k_rub": settings.price_out_per_1k_rub, "cases": results}
    (ROOT / "eval" / "scenarios.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
