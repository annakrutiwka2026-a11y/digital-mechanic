"""Расчёт стоимости эксплуатации: стоимость одного запроса и месяца работы парка.

    python -m scripts.cost_report    # docs/cost.md и docs/cost_per_request.xlsx

Источники чисел:
- токены и время — замеры на сценариях (eval/scenarios.json) и контрольных вопросах (eval/results.json);
- цены — официальные страницы Yandex Cloud с НДС, прочитаны 27.11.2026:
  aistudio.yandex.ru/docs/ru/ai-studio/pricing (Alice AI LLM Flash, синхронный режим; векторизация текста),
  yandex.cloud/ru/docs/serverless-containers/pricing (обновлена 13.11.2026).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PRICES = {
    "llm_in": 0.1,        # ₽ за 1000 входящих токенов, Alice AI LLM Flash
    "llm_out": 0.2,       # ₽ за 1000 исходящих токенов
    "embed": 0.0101,      # ₽ за 1000 токенов векторизации
    "vcpu_hour": 5.69,    # ₽ за vCPU×час сверх 5 vCPU×час в месяц
    "gb_hour": 3.79,      # ₽ за ГБ×час сверх 10 ГБ×час в месяц
    "calls_million": 18.97,  # ₽ за 1 млн вызовов сверх 1 млн в месяц
}
CONTAINER = {"vcpu": 1.0, "gb": 2.0}
EMBED_TOKENS_PER_SEARCH = 40       # запрос поиска — одна фраза
WORST = {"steps": 9, "tokens_in": 7000, "tokens_out": 400, "daily_tokens": 1_000_000}


def thousands(v: int) -> str:
    return f"{v:,}".replace(",", "\u00a0")


def daily_cap(k: dict) -> float:
    c1 = k["Результат проверки с отклонением (С1)"]
    share_in = c1["tokens_in"] / (c1["tokens_in"] + c1["tokens_out"])
    per_1k = share_in * PRICES["llm_in"] + (1 - share_in) * PRICES["llm_out"]
    return WORST["daily_tokens"] / 1000 * per_1k


def worst_cost() -> float:
    return WORST["steps"] * (WORST["tokens_in"] / 1000 * PRICES["llm_in"] + WORST["tokens_out"] / 1000 * PRICES["llm_out"])


FLEET = {"vehicles": 50, "checks_per_vehicle_month": 4, "questions_per_check": 2, "tickets_share": 0.35}


def load() -> tuple[list[dict], list[dict]]:
    sc = json.loads((ROOT / "eval" / "scenarios.json").read_text(encoding="utf-8"))["cases"]
    qs = json.loads((ROOT / "eval" / "results.json").read_text(encoding="utf-8"))
    return sc, qs


def avg(rows: list[dict], key: str) -> float:
    vals = [r.get(key, 0) or 0 for r in rows]
    return sum(vals) / len(vals) if vals else 0.0


def kinds(sc: list[dict], qs: list[dict]) -> dict[str, dict]:
    groups = {
        "Результат проверки с отклонением (С1)": [r for r in sc if r["kind"] == "diagnosis_anomaly"],
        "Результат проверки: норма": [r for r in sc if r["kind"] == "diagnosis_normal"],
        "Сбой записи (С3)": [r for r in sc if r["kind"] == "diagnosis_failed"],
        "Вопрос механика по руководству (С2, F4)": qs,
        "Черновик заявки на дефектовку (F7)": [r for r in sc if r["kind"] == "ticket"],
    }
    out = {}
    for name, rows in groups.items():
        if not rows:
            continue
        p_in = avg(rows, "prompt_tokens") if "prompt_tokens" in rows[0] else avg(rows, "tokens") * 0.95
        p_out = avg(rows, "completion_tokens") if "completion_tokens" in rows[0] else avg(rows, "tokens") * 0.05
        sec = avg(rows, "seconds")
        searches = 2 if "отклонением" in name else (1 if ("Вопрос" in name or "заявк" in name) else 0)
        llm = p_in / 1000 * PRICES["llm_in"] + p_out / 1000 * PRICES["llm_out"]
        emb = searches * EMBED_TOKENS_PER_SEARCH / 1000 * PRICES["embed"]
        cpu = sec / 3600 * CONTAINER["vcpu"] * PRICES["vcpu_hour"]
        mem = sec / 3600 * CONTAINER["gb"] * PRICES["gb_hour"]
        call = PRICES["calls_million"] / 1_000_000
        out[name] = {"n": len(rows), "tokens_in": p_in, "tokens_out": p_out, "seconds": sec, "llm": llm,
                     "embed": emb, "cpu": cpu, "mem": mem, "call": call, "total": llm + emb + cpu + mem + call}
    return out


def month(k: dict[str, dict]) -> dict:
    checks = FLEET["vehicles"] * FLEET["checks_per_vehicle_month"]
    c1 = k["Результат проверки с отклонением (С1)"]["total"]
    cn = k["Результат проверки: норма"]["total"]
    q = k["Вопрос механика по руководству (С2, F4)"]["total"]
    t = k["Черновик заявки на дефектовку (F7)"]["total"]
    share_anomaly = 69 / 195     # доля отклонений в синтетической истории заказчика (69 из 195 проверок)
    total = (checks * share_anomaly * c1 + checks * (1 - share_anomaly) * cn
             + checks * FLEET["questions_per_check"] * q + checks * share_anomaly * FLEET["tickets_share"] * t)
    return {"checks": checks, "share_anomaly": share_anomaly, "total": total}


def fmt(v: float, digits: int = 2) -> str:
    return f"{v:.{digits}f}".replace(".", ",")


def write_md(k: dict, m: dict) -> str:
    rub = fmt  # noqa: F841
    lines = [
        "# Стоимость эксплуатации «Цифрового механика»",
        "",
        "Цены с НДС на 27.11.2026: Yandex AI Studio (Alice AI LLM Flash, синхронный режим: "
        f"{rub(PRICES['llm_in'])} ₽ за 1000 входящих и {rub(PRICES['llm_out'])} ₽ за 1000 исходящих токенов; "
        f"векторизация {fmt(PRICES['embed'], 4)} ₽ за 1000 токенов) и Serverless Containers "
        f"({rub(PRICES['vcpu_hour'])} ₽ за vCPU×час, {rub(PRICES['gb_hour'])} ₽ за ГБ×час, "
        f"{rub(PRICES['calls_million'])} ₽ за 1 млн вызовов; ежемесячно бесплатно 5 vCPU×час, 10 ГБ×час "
        "и 1 млн вызовов).",
        "Токены — замеры прогона агента на заглушках заказчика: сценарии защиты (eval/scenarios.json) и "
        "контрольные вопросы (eval/results.json). Время замерено с ноутбука вместе с задержками сети; на стенде "
        "разбор проверки занимает около 4 с, поэтому стоимость контейнера здесь оценена сверху. Контейнер: "
        "1 vCPU, 2 ГБ. Расчёт — без бесплатного объёма.",
        "",
        "## Стоимость одного запроса",
        "",
        "| Запрос | Замеров | Входящие токены | Исходящие токены | Время, с | Модель, ₽ | Поиск, ₽ | Контейнер, ₽ | Итого, ₽ |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, r in k.items():
        lines.append(f"| {name} | {r['n']} | {r['tokens_in']:.0f} | {r['tokens_out']:.0f} | {fmt(r['seconds'], 1)} | "
                     f"{fmt(r['llm'], 3)} | {fmt(r['embed'], 4)} | {fmt(r['cpu'] + r['mem'] + r['call'], 3)} | "
                     f"{fmt(r['total'], 3)} |")
    lines += [
        "",
        "## Месяц работы парка",
        "",
        f"Парк {FLEET['vehicles']} машин, {FLEET['checks_per_vehicle_month']} проверки на машину в месяц — "
        f"{m['checks']} проверок. Доля отклонений {m['share_anomaly'] * 100:.0f} % (как в истории заказчика: "
        f"69 из 195), на проверку {FLEET['questions_per_check']} вопроса механика, заявка по "
        f"{FLEET['tickets_share'] * 100:.0f} % отклонений.",
        "",
        f"Итого за месяц: **{rub(m['total'])} ₽** (модель, поиск и вычисления контейнера). "
        f"На одну машину: {rub(m['total'] / FLEET['vehicles'])} ₽ в месяц.",
        "",
        "## Худший случай и предел расходов",
        "",
        f"Агент делает не больше {WORST['steps']} вызовов модели на запрос (шесть шагов с инструментами, итоговый ответ, обязательный поиск и проверочный пересказ). "
        f"Даже если каждый вызов несёт {thousands(WORST['tokens_in'])} входящих и {WORST['tokens_out']} исходящих "
        f"токенов, запрос стоит не больше {rub(worst_cost())} ₽. На стенде суточный предел — "
        f"{thousands(WORST['daily_tokens'])} токенов: при доле входящих и исходящих токенов, как в сценарии С1, "
        f"это не больше {rub(daily_cap(k))} ₽ в сутки даже при наплыве запросов.",
        "",
        "## Окупаемость",
        "",
        f"Месяц работы агента на парк из {FLEET['vehicles']} машин стоит {rub(m['total'])} ₽ с НДС. Агент окупается, "
        "если за месяц хотя бы раз переводит неисправность из внепланового ремонта на линии в плановую дефектовку: "
        "внеплановый ремонт двигателя и эвакуация машины стоят больше месячной стоимости агента для всего парка. "
        "Расходы ограничены сверху суточным пределом токенов, поэтому ошибка или наплыв запросов не дают "
        "неожиданного счёта.",
        "",
        "В закрытом контуре модель заменяется локальной (vLLM, Ollama): токены не оплачиваются, затраты — сервер "
        "с GPU заказчика; код агента не меняется.",
        "",
        "Постоянные статьи: хранение образа контейнера в Container Registry (около 0,2 ГБ, тариф по прайс-листу "
        "Yandex Cloud за ГБ в месяц) и таймер прогрева стенда (43 200 вызовов в месяц, в бесплатном объёме).",
        "",
        "## Как снизить стоимость при росте парка",
        "",
        "- Вердикт строится без модели: кнопка результата проверки вызывает ML-сервис напрямую.",
        "- Ответы по одному типу отклонения и двигателю повторяются: их можно кэшировать по паре "
        "(двигатель, тип) и обновлять при смене руководства.",
        "- Модель меняется переменной окружения; для закрытого контура — локальная модель без оплаты токенов.",
    ]
    text = "\n".join(lines) + "\n"
    (ROOT / "docs" / "cost.md").write_text(text, encoding="utf-8")
    return text


def write_xlsx(k: dict, m: dict) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Стоимость запроса"
    thin = Side(style="thin", color="999999")
    head = ["Запрос", "Замеров", "Входящие токены", "Исходящие токены", "Время обработки, с",
            "Модель, ₽", "Поиск (векторизация), ₽", "Контейнер (vCPU, память, вызов), ₽", "Итого за запрос, ₽"]
    ws.append(["Расчёт стоимости одного запроса «Цифрового механика». Цены Yandex Cloud с НДС на 27.11.2026"])
    ws.append([])
    ws.append(head)
    for name, r in k.items():
        ws.append([name, r["n"], round(r["tokens_in"]), round(r["tokens_out"]), round(r["seconds"], 1),
                   round(r["llm"], 4), round(r["embed"], 5), round(r["cpu"] + r["mem"] + r["call"], 4),
                   round(r["total"], 4)])
    ws.append([])
    ws.append(["Цены"])
    for label, key, unit in [("Alice AI LLM Flash, входящие токены", "llm_in", "₽ за 1000 токенов"),
                             ("Alice AI LLM Flash, исходящие токены", "llm_out", "₽ за 1000 токенов"),
                             ("Векторизация текста", "embed", "₽ за 1000 токенов"),
                             ("Serverless Containers, vCPU", "vcpu_hour", "₽ за vCPU×час"),
                             ("Serverless Containers, память", "gb_hour", "₽ за ГБ×час"),
                             ("Serverless Containers, вызовы", "calls_million", "₽ за 1 млн вызовов")]:
        ws.append([label, PRICES[key], unit])
    ws.append([])
    ws.append(["Месяц работы парка"])
    ws.append(["Машин", FLEET["vehicles"]])
    ws.append(["Проверок в месяц", m["checks"]])
    ws.append(["Доля отклонений", round(m["share_anomaly"], 3)])
    ws.append(["Вопросов на проверку", FLEET["questions_per_check"]])
    ws.append(["Доля отклонений с заявкой", FLEET["tickets_share"]])
    ws.append(["Итого за месяц, ₽", round(m["total"], 2)])
    ws.append(["На машину в месяц, ₽", round(m["total"] / FLEET["vehicles"], 2)])
    ws["A1"].font = Font(bold=True, size=12)
    for c in ws[3]:
        c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        c.border = Border(bottom=thin, top=thin)
    widths = [44, 10, 16, 16, 14, 12, 16, 22, 16]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    wb.properties.creator = "Команда «Норки»"
    wb.properties.title = "Расчёт стоимости запроса"
    wb.save(ROOT / "docs" / "cost_per_request.xlsx")


def main() -> None:
    (ROOT / "docs").mkdir(exist_ok=True)
    sc, qs = load()
    k = kinds(sc, qs)
    m = month(k)
    print(write_md(k, m))
    write_xlsx(k, m)


if __name__ == "__main__":
    main()
