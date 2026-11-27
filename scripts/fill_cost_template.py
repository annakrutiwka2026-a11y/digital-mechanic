"""Заполнение шаблона организатора «ИИкузница — калькулятор экономики решения» по замерам агента.

    python -m scripts.fill_cost_template <шаблон.xlsx> docs/iikuznitsa_cost_calculator.xlsx

Числа берутся из eval/scenarios.json и eval/results.json; цены — те же, что в scripts/cost_report.py,
пересчитанные без НДС (шаблон требует суммы без НДС; ставка НДС 22 %).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.cost_report import FLEET, PRICES, kinds, load, month  # noqa: E402

VAT = 1.22


def no_vat_per_million(price_per_1k_with_vat: float) -> float:
    return round(price_per_1k_with_vat * 1000 / VAT, 2)


def fmt(v: float, digits: int = 2) -> str:
    return f"{v:.{digits}f}".replace(".", ",")


def main() -> None:
    template, out = Path(sys.argv[1]), Path(sys.argv[2])
    sc, qs = load()
    k = kinds(sc, qs)
    c1 = k["Результат проверки с отклонением (С1)"]
    q = k["Вопрос механика по руководству (С2, F4)"]
    norm = k["Результат проверки: норма"]
    failed = k["Сбой записи (С3)"]
    m = month(k)
    calls = sum(r.get("llm_calls", 1) for r in sc if r["kind"] == "diagnosis_anomaly") / max(
        1, sum(1 for r in sc if r["kind"] == "diagnosis_anomaly"))

    wb = load_workbook(template)
    ws = wb.active
    rows = [
        ("Разбор проверки с отклонением: ответ агента по руководству (С1)", "Alice AI LLM Flash, Yandex AI Studio",
         round(calls, 2), round(c1["tokens_in"]), round(c1["tokens_out"]),
         no_vat_per_million(PRICES["llm_in"]), no_vat_per_million(PRICES["llm_out"]), "₽"),
        ("Поиск по руководствам двигателя: векторы двух запросов", "YandexGPT Embeddings text-search-query",
         2, 40, 0, no_vat_per_million(PRICES["embed"]), 0, "₽"),
    ]
    for i, row in enumerate(rows):
        r = 9 + i
        for col, val in zip("ABCDEFGH", row):
            ws[f"{col}{r}"] = val

    def per_request(kd: dict) -> float:
        return kd["llm"] / VAT

    infra = c1["cpu"] + c1["mem"] + c1["call"]
    ws["A17"] = (f"Цены Yandex AI Studio на 27.11.2026 (aistudio.yandex.ru/docs/ru/ai-studio/pricing): Alice AI LLM Flash "
                 f"{fmt(PRICES['llm_in'])}/{fmt(PRICES['llm_out'])} ₽ за 1000 токенов с НДС, здесь без НДС 22 %. "
                 f"Токены — среднее по {c1['n']} замерам сценария С1 на заглушках заказчика (eval/scenarios.json).")
    ws["A18"] = (f"Другие запросы, без НДС: вопрос механика по руководству {fmt(per_request(q))} ₽ "
                 f"(среднее по {len(qs)} контрольным вопросам), норма {fmt(per_request(norm))} ₽, сбой записи "
                 f"{fmt(per_request(failed))} ₽. Вердикт строится без модели.")
    ws["A19"] = (f"Хостинг: Yandex Serverless Containers 1 vCPU, 2 ГБ — не больше {fmt(infra / VAT)} ₽ на запрос сверх "
                 f"бесплатного объёма. Парк {FLEET['vehicles']} ТС, {m['checks']} проверок в месяц — "
                 f"{fmt(m['total'] / VAT)} ₽ в месяц без НДС (docs/cost.md).")
    wb.properties.lastModifiedBy = "Иван Родионов"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(json.dumps({"rows": rows, "comment": [ws["A17"].value, ws["A18"].value, ws["A19"].value],
                      "check_rub_no_vat": round(sum(r[2] * (r[3] * r[5] + r[4] * r[6]) / 1e6 for r in rows), 4)},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
