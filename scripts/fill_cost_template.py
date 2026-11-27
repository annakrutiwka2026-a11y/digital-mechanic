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

from scripts.cost_report import FLEET, PRICES, WORST, daily_cap, kinds, load, month, worst_cost  # noqa: E402

VAT = 1.22
SEARCHES_C1 = 2     # разбор отклонения: два запроса к руководству (app/agent/loop.py, _fault_queries)
LINE_CHARS = 125    # знаков в строке объединённых ячеек A:J при шрифте 10 пт (с запасом)


def no_vat_per_million(price_per_1k_with_vat: float) -> float:
    return round(price_per_1k_with_vat * 1000 / VAT, 2)


def fmt(v: float, digits: int = 2) -> str:
    return f"{v:.{digits}f}".replace(".", ",")


def dative(n: int, one: str, many: str) -> str:
    """«по 21 контрольному вопросу», «по 3 замерам»."""
    return one if n % 10 == 1 and n % 100 != 11 else many


def plural(n: int, one: str, few: str, many: str) -> str:
    """«21 контрольный вопрос», «22 контрольных вопроса», «25 контрольных вопросов»."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def thousands(v: int) -> str:
    return f"{v:,}".replace(",", " ")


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
         SEARCHES_C1, 40, 0, no_vat_per_million(PRICES["embed"]), 0, "₽"),
    ]
    for i, row in enumerate(rows):
        r = 9 + i
        for col, val in zip("ABCDEFGH", row):
            ws[f"{col}{r}"] = val

    def per_request(kd: dict) -> float:
        return kd["llm"] / VAT

    infra = c1["cpu"] + c1["mem"] + c1["call"]
    n_c1, n_q = c1["n"], len(qs)
    comment = [
        (f"Допущения: токены — среднее по {n_c1} {dative(n_c1, 'замеру', 'замерам')} сценария С1 на заглушках "
         f"заказчика (eval/scenarios.json); вердикт строится без модели, разбор по руководству — {calls:g} вызов модели "
         f"и {SEARCHES_C1} поисковых запроса. Прайс Yandex AI Studio на 27.11.2026 "
         f"(aistudio.yandex.ru/docs/ru/ai-studio/pricing): Alice AI LLM Flash — {fmt(PRICES['llm_in'])} ₽ за 1000 "
         f"входящих и {fmt(PRICES['llm_out'])} ₽ за 1000 исходящих токенов, векторизация — "
         f"{fmt(PRICES['embed'], 4)} ₽ за 1000 токенов, с НДС; здесь суммы без НДС 22 %."),
        (f"Своих серверов нет: Yandex Serverless Containers 1 vCPU, 2 ГБ "
         f"(yandex.cloud/ru/docs/serverless-containers/pricing) — не больше {fmt(infra / VAT)} ₽ на запрос сверх "
         f"бесплатного объёма. Другие запросы: вопрос механика по руководству — в среднем не больше "
         f"{fmt(per_request(q))} ₽ ({n_q} {plural(n_q, 'контрольный вопрос', 'контрольных вопроса', 'контрольных вопросов')}), норма — {fmt(per_request(norm))} ₽, сбой записи — "
         f"{fmt(per_request(failed))} ₽. Парк {FLEET['vehicles']} ТС, {m['checks']} проверок в месяц, "
         f"{FLEET['questions_per_check']} вопроса механика на проверку — {fmt(m['total'] / VAT)} ₽ в месяц без НДС "
         f"({fmt(m['total'])} ₽ с НДС, docs/cost.md)."),
        (f"Что изменит цифры: доля проверок с отклонением (в истории заказчика {m['share_anomaly'] * 100:.0f} %) и "
         f"число вопросов механика; длинный диалог — не больше {WORST['steps']} вызовов модели, худший запрос до "
         f"{fmt(worst_cost() / VAT)} ₽; цены облака. Суточный предел стенда — {thousands(WORST['daily_tokens'])} "
         f"токенов, не больше {fmt(daily_cap(k) / VAT)} ₽ в сутки. В закрытом контуре локальная модель: вместо оплаты "
         f"токенов — затраты на свой сервер с GPU."),
    ]
    # подсказка шаблона (A16): допущения, ссылки на прайсы, затраты на свои серверы, что может изменить цифры
    for topic in ("Допущения", "/pricing", "Своих серверов", "Что изменит цифры"):
        assert any(topic in line for line in comment), topic
    for r, text in zip((17, 18, 19), comment):
        ws[f"A{r}"] = text
        lines = -(-len(text) // LINE_CHARS)
        ws.row_dimensions[r].height = 13.5 * lines + 3     # объединённые ячейки не подбирают высоту сами
    wb.properties.lastModifiedBy = "Иван Родионов"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(json.dumps({"rows": rows, "comment": [ws["A17"].value, ws["A18"].value, ws["A19"].value],
                      "check_rub_no_vat": round(sum(r[2] * (r[3] * r[5] + r[4] * r[6]) / 1e6 for r in rows), 4)},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
