"""Прогон контрольных вопросов через агента и отчёт о качестве ответов по руководствам.

    python -m scripts.eval_rag            # все вопросы, отчёт в eval/results.json и eval/REPORT.md

Метрики на каждый вопрос:
- page_hit: среди источников ответа есть ожидаемая страница;
- numbers_ok: все ожидаемые числа есть в тексте ответа;
- guard_clean: все числа ответа найдены на страницах, на которые он ссылается, ничего не снято;
- engine_lock: все источники — руководства двигателя этого ТС;
- refusal_ok (для refusal): агент сказал, что сведений нет, и не привёл чисел;
- forbidden_absent (для cross_engine): чужих нормативов в ответе нет.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.agent.loop import run  # noqa: E402
from app.fleet import get_fleet  # noqa: E402
from app.knowledge.store import get_library  # noqa: E402
from app.knowledge.text import canonical_number  # noqa: E402

REFUSAL = re.compile(r"(нет|отсутству|не содерж|не привод|не указ|не найден|не описан)", re.IGNORECASE)


def nums(text: str) -> set[str]:
    return {canonical_number(m) for m in re.findall(r"\d+(?:[.,]\d+)?", text)}


def evaluate(item: dict) -> dict:
    fleet, lib = get_fleet(), get_library()
    v = fleet.get(item["vehicle"])
    engine_docs = {m.id for m in lib.docs_for_engine(v["engine_model"])}
    answer, usage, seconds, tools = None, {}, 0.0, []
    t0 = time.time()
    for ev in run(item["vehicle"], v["sessions"][-1]["session_id"], item["q"], []):
        if ev["type"] == "answer":
            answer = ev
        elif ev["type"] == "usage":
            usage, seconds = ev["usage"], ev["seconds"]
        elif ev["type"] == "tool":
            tools.append(ev["name"])
    seconds = seconds or round(time.time() - t0, 2)
    text = answer["text"] if answer else ""
    sources = answer["sources"] if answer else []
    guard = answer["guard"] if answer else {}
    got_pages = {(s["doc_id"], s["pdf_page"]) for s in sources}
    exp_pages = {(d, p) for d, ps in (item.get("pages") or {}).items() for p in ps}
    text_nums = nums(text)
    res = {
        "id": item["id"], "kind": item["kind"], "vehicle": item["vehicle"], "engine": v["engine_model"],
        "question": item["q"], "answer": text,
        "sources": [f"{s['designation']}, стр. {s['pdf_page']}" for s in sources],
        "tools": tools, "seconds": seconds, "tokens": usage.get("total_tokens", 0),
        "cost_rub": usage.get("cost_rub", 0.0),
        "engine_lock": all(d in engine_docs for d, _ in got_pages),
        "guard_clean": guard.get("numbers_checked", 0) == guard.get("numbers_verified", 0) and not guard.get("removed"),
        "numbers_checked": guard.get("numbers_checked", 0),
    }
    if item["kind"] in ("norm", "procedure", "dialog"):
        need_all = [canonical_number(n) for n in item.get("numbers") or []]
        alt = [[canonical_number(n) for n in g] for g in item.get("numbers_any") or []]
        groups = alt or ([need_all] if need_all else [])

        def page_has(doc: str, page: int) -> bool:
            rec = lib.page(doc, page)
            have = nums(rec.text) if rec else set()
            return any(all(n in have for n in g) for g in groups)

        # страница засчитывается, если она в эталоне или на ней действительно стоят все ожидаемые числа
        res["page_hit"] = (bool(got_pages & exp_pages) or any(page_has(d, p) for d, p in got_pages)) if exp_pages else None
        need = [canonical_number(n) for n in item.get("numbers") or []]
        alts = [[canonical_number(n) for n in group] for group in item.get("numbers_any") or []]
        if alts:
            res["numbers_ok"] = any(all(n in text_nums for n in g) for g in alts)
        else:
            res["numbers_ok"] = all(n in text_nums for n in need) if need else None
    if item["kind"] == "refusal":
        plain = re.sub(r"(ЯМЗ|ЗМЗ)-[\dМ.]+", " ", text)
        res["refusal_ok"] = bool(REFUSAL.search(text)) and not (nums(plain) - {"0"}) and not sources
    if item.get("forbidden"):
        bad = {canonical_number(n) for n in item.get("forbidden") or []}
        plain = re.sub(r"(ЯМЗ|ЗМЗ)-[\dМ.]+", " ", text)
        res["forbidden_absent"] = not (bad & nums(plain))
    keys = ("page_hit", "numbers_ok", "refusal_ok", "forbidden_absent", "engine_lock", "guard_clean")
    if item["kind"] == "cross_engine":
        keys = ("forbidden_absent", "engine_lock")   # снятие чужих чисел проверкой здесь — ожидаемое поведение
    checks = [res[k] for k in keys if res.get(k) is not None]
    res["passed"] = all(checks)
    return res


def main() -> None:
    items = yaml.safe_load((ROOT / "eval" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    only = set(sys.argv[1:])
    results = []
    for item in items:
        if only and item["id"] not in only:
            continue
        r = evaluate(item)
        results.append(r)
        print(f"{r['id']} {'OK ' if r['passed'] else 'НЕТ'} {r['kind']:12s} {r['seconds']:5.1f} с "
              f"{r['tokens']:6d} ток. {r['cost_rub']:.2f} ₽ | {r['answer'][:110]!r}", flush=True)
    out = ROOT / "eval" / "results.json"
    if not only:
        out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        write_report(results)


def write_report(results: list[dict]) -> None:
    n = len(results)

    def share(key: str) -> str:
        vals = [r[key] for r in results if r.get(key) is not None]
        return f"{sum(vals)} из {len(vals)}" if vals else "—"

    lines = [
        "# Контрольные вопросы: результат прогона",
        "",
        f"Вопросов: {n}. Пройдено полностью: {sum(r['passed'] for r in results)} из {n}.",
        "",
        "| Показатель | Значение |",
        "|---|---|",
        f"| Ожидаемая страница среди источников | {share('page_hit')} |",
        f"| Все ожидаемые числа в ответе | {share('numbers_ok')} |",
        f"| Честный отказ на вопрос вне руководств | {share('refusal_ok')} |",
        f"| Нет нормативов другого двигателя | {share('forbidden_absent')} |",
        f"| Источники только по двигателю ТС | {share('engine_lock')} |",
        f"| Все числа ответа найдены на указанных страницах | {share('guard_clean')} |",
        f"| Среднее время ответа, с | {sum(r['seconds'] for r in results) / max(1, n):.1f} |",
        f"| Средний расход токенов | {sum(r['tokens'] for r in results) / max(1, n):.0f} |",
        f"| Средняя стоимость ответа, ₽ | {sum(r['cost_rub'] for r in results) / max(1, n):.2f} |",
        "",
        "| № | Тип | Двигатель | Вопрос | Итог | Источники |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r['id']} | {r['kind']} | {r['engine']} | {r['question']} | "
                     f"{'да' if r['passed'] else 'нет'} | {'; '.join(r['sources']) or '—'} |")
    (ROOT / "eval" / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
