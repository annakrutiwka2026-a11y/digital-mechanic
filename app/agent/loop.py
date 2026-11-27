"""Цикл агента: модель выбирает инструменты, ответ проходит проверку цифр по страницам руководства."""
from __future__ import annotations

import json
import re
import time
from typing import Iterator

from app.agent import llm
from app.agent.prompts import SYSTEM, context_block
from app.agent.tools import TOOL_SPECS, RunState, run_tool, tool_result_message
from app.fleet import get_fleet
from app.knowledge.guard import check_answer
from app.knowledge.search import search_manuals
from app.knowledge.store import get_library
from app.knowledge.text import canonical_number

MAX_STEPS = 6


def _masks(st: RunState, vehicle: dict) -> list[str]:
    lib = get_library()
    masks = [st.vehicle_id, vehicle.get("garage_no") or "", vehicle.get("model") or "", vehicle.get("make") or ""]
    for m in lib.manuals.values():
        masks.append(m.designation)
        masks += list(m.engines)
    for e in {m for man in lib.manuals.values() for m in man.engines}:
        masks += re.findall(r"\d{3,5}(?:\.\d+)?(?:М2)?", e)
    for s in vehicle.get("sessions", []):
        masks.append(s["session_id"])
    masks += ["ЯМЗ-236", "ЯМЗ-536", "ЗМЗ-5234", "ЗМЗ-409", "ЗМЗ-40904", "ЗМЗ-40905",
              "ЯМЗ", "ЗМЗ", "НейроДВС", "mock-v1", "F01", "F14"]
    return masks


def _ml_numbers(st: RunState, vehicle: dict) -> set[str]:
    """Числа из ответа ML текущей проверки (score, уверенность — дробью и в процентах) и score прошлых
    отклонений. Они сверяются с JSON ML, а не со страницами руководства."""
    nums: set[str] = set()
    for s in vehicle.get("sessions", []):
        current = s["session_id"] == st.session_id
        if not current and s["status"] != "anomaly":
            continue
        for k in ("anomaly_score", "confidence"):
            v = s.get(k)
            if v is None:
                continue
            nums.add(canonical_number(f"{v}"))
            if current:
                nums.add(str(int(round(v * 100))))
        if current:
            for m in re.findall(r"\d+(?:[.,]\d+)?", s.get("description") or ""):
                nums.add(canonical_number(m))
    return nums


def run(vehicle_id: str, session_id: str | None, message: str, history: list[dict], mode: str = "mechanic",
        known_sources: list[dict] | None = None, action: str | None = None) -> Iterator[dict]:
    """Генератор событий для интерфейса: tool, verdict, search, ticket_draft, answer, usage, error."""
    t0 = time.time()
    fleet = get_fleet()
    vehicle = fleet.get(vehicle_id)
    if not vehicle:
        yield {"type": "error", "text": f"ТС {vehicle_id} нет в парке"}
        return
    lib = get_library()
    engine = vehicle["engine_model"]
    st = RunState(vehicle_id=vehicle_id, session_id=session_id, engine=engine)
    known_lines = []
    for s in known_sources or []:
        try:
            doc, page = str(s["doc_id"]), int(s["pdf_page"])
        except (KeyError, TypeError, ValueError):
            continue
        rec = lib.page(doc, page)
        if rec and doc in st.allowed_docs:
            n = st.add_source(doc, page, rec.text[:1200])
            known_lines.append(f"[{n}] {lib.manuals[doc].designation}, стр. {page}")
    usage = llm.Usage()
    engine_docs = [m.designation for m in lib.docs_for_engine(engine)]
    messages = [
        {"role": "system", "content": SYSTEM.replace("{engine}", engine)},
        {"role": "system", "content": context_block(vehicle, engine_docs, session_id, mode, known_lines)},
    ]
    for h in history[-10:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": str(h["content"])[:3000]})
    messages.append({"role": "user", "content": message})

    final = None
    auto_searched = False
    permit_searched = False
    if action == "diagnose" and session_id:
        # F2: кнопка «Получить результат диагностики» вызывает ML-сервис сразу, вердикт показывается без ожидания
        # модели. Дальше модель получает результат как вызов инструмента и сама решает, что делать.
        args = {"vehicle_id": vehicle_id, "session_id": session_id}
        yield {"type": "tool", "name": "get_diagnosis", "args": args}
        before = len(st.events)
        result = run_tool("get_diagnosis", args, st)
        for ev in st.events[before:]:
            yield ev
        if "error" in result:
            yield {"type": "tool_error", "name": "get_diagnosis", "text": result["error"]}
        messages.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": "button_diagnose", "type": "function",
             "function": {"name": "get_diagnosis", "arguments": json.dumps(args, ensure_ascii=False)}}]})
        messages.append(tool_result_message("button_diagnose", "get_diagnosis", result))
    try:
        for step in range(MAX_STEPS):
            # После отклонения модель обязана обратиться к инструментам (обычно — к поиску по руководству),
            # но какой инструмент и с каким запросом вызвать, решает сама.
            must_act = (st.verdict is not None and st.verdict.get("status") == "anomaly"
                        and not any(ev.get("type") == "search" for ev in st.events))
            msg = llm.chat(messages, TOOL_SPECS, usage, tool_choice="required" if must_act else None)
            calls = msg.get("tool_calls") or []
            if not calls:
                searched = any(ev.get("type") == "search" for ev in st.events)
                if st.verdict and st.verdict.get("status") == "anomaly" and not searched and not auto_searched:
                    # Правило агента: рекомендации по отклонению — только по найденным страницам руководства.
                    auto_searched = True
                    yield from _auto_fault_search(st, messages)
                    continue
                final = (msg.get("content") or "").strip()
                break
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for tc in calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                yield {"type": "tool", "name": name, "args": args}
                before = len(st.events)
                result = run_tool(name, args, st)
                for ev in st.events[before:]:
                    yield ev
                if "error" in result:
                    yield {"type": "tool_error", "name": name, "text": result["error"]}
                messages.append(tool_result_message(tc.get("id") or name, name, result))
        if final is None:
            msg = llm.chat(messages + [{"role": "user", "content": "Дай итоговый ответ механику по найденному."}],
                           None, usage)
            final = (msg.get("content") or "").strip()
        searched = any(ev.get("type") == "search" for ev in st.events)
        cited = _has_real_citation(final, st)
        if not searched and _needs_manual(message, final) and (not cited or _REFUSAL.search(final)):
            # Правило агента: «в руководстве нет» допустимо только после поиска по руководству.
            query = _auto_query(message, st, vehicle)
            yield {"type": "tool", "name": "search_manual", "args": {"query": query}}
            before = len(st.events)
            result = run_tool("search_manual", {"query": query}, st)
            for ev in st.events[before:]:
                yield ev
            messages.append({"role": "assistant", "content": "", "tool_calls": [
                {"id": "auto_search", "type": "function",
                 "function": {"name": "search_manual", "arguments": json.dumps({"query": query}, ensure_ascii=False)}}]})
            messages.append(tool_result_message("auto_search", "search_manual", result))
            msg = llm.chat(messages, None, usage)
            final = (msg.get("content") or "").strip()
        if _PERMIT_TOPIC.search(message) and not _permission_supported(final, st) and not permit_searched:
            # Вопрос «можно ли эксплуатировать / перегнать»: ищем в руководстве само требование о запрете.
            permit_searched = True
            query = _auto_query(message, st, vehicle)
            yield {"type": "tool", "name": "search_manual", "args": {"query": query}}
            before = len(st.events)
            result = run_tool("search_manual", {"query": query}, st)
            for ev in st.events[before:]:
                yield ev
            messages.append({"role": "assistant", "content": final})
            messages.append({"role": "assistant", "content": "", "tool_calls": [
                {"id": "permit_search", "type": "function",
                 "function": {"name": "search_manual", "arguments": json.dumps({"query": query}, ensure_ascii=False)}}]})
            messages.append(tool_result_message("permit_search", "search_manual", result))
            messages.append({"role": "user", "content": (
                "Ответь на вопрос механика по найденным фрагментам: если в руководстве есть запрет или требование "
                "остановить двигатель, процитируй его со ссылкой [n]; если такого требования нет, так и скажи.")})
            msg = llm.chat(messages, None, usage)
            final = (msg.get("content") or "").strip()
        if (st.sources and _needs_manual(message, final) and not _has_real_citation(final, st)
                and not _REFUSAL.search(final)):
            # Технический ответ без ссылок на найденные страницы: один пересказ строго по фрагментам.
            messages.append({"role": "assistant", "content": final})
            messages.append({"role": "user", "content": (
                "Перепиши ответ только по найденным фрагментам руководства: после каждого утверждения поставь номер "
                "источника [n]. Утверждения, которых нет во фрагментах, удали. Если ответа во фрагментах нет, "
                f"напиши: «В руководстве на {st.engine} этих сведений нет»."
            )})
            msg = llm.chat(messages, None, usage)
            final = (msg.get("content") or "").strip()
    except llm.LLMError as e:
        yield from _fallback(st, message, str(e))
        yield {"type": "usage", "usage": usage.as_dict(), "seconds": round(time.time() - t0, 2)}
        return

    yield _answer_event(final, st, vehicle)
    yield {"type": "usage", "usage": usage.as_dict(), "seconds": round(time.time() - t0, 2)}


_TECH = re.compile(r"момент|затяжк|зазор|давлени|норм|допуск|размер|порядок|провер|регулир|замен|ремонт|"
                   r"перегна|эксплуатац|опасн|причин|признак|температур|масл|ремн|клапан|подшипник|топлив|"
                   r"масса|объ[её]м|частот|мощност|момен", re.IGNORECASE)


_REFUSAL = re.compile(r"(сведений\s+(по\s+\S+\s+)?нет|нет\s+сведений|не\s+найден|подтверждённых сведений)", re.IGNORECASE)


def _auto_fault_search(st: RunState, messages: list[dict]):
    for q in _fault_queries(st):
        call_id = f"auto_{len(messages)}"
        yield {"type": "tool", "name": "search_manual", "args": {"query": q}}
        before = len(st.events)
        result = run_tool("search_manual", {"query": q, "k": 4}, st)
        for ev in st.events[before:]:
            yield ev
        messages.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": call_id, "type": "function",
             "function": {"name": "search_manual", "arguments": json.dumps({"query": q}, ensure_ascii=False)}}]})
        messages.append(tool_result_message(call_id, "search_manual", result))


def _fault_queries(st: RunState) -> list[str]:
    v = st.verdict or {}
    title = v.get("anomaly_title") or ""
    return [f"{title}: признаки и причины неисправности, возможные неисправности и способы устранения",
            f"{title}: проверка, нормативные значения, порядок регулировки и ремонта"]


_PERMIT_TOPIC = re.compile(r"эксплуатац|выпуск|выпуска|перегон|перегна|своим ходом|ехать|движени[ея]", re.IGNORECASE)
_PERMIT_VERDICT = re.compile(r"\bнельзя\b|не\s+допуска|запрещ|\bдопуска|разреша|\bможно\b|\bнет\b", re.IGNORECASE)
_PROHIBITION = re.compile(
    r"не\s+допускается|запрещается|запрещена|запрещено|не\s+разрешается|недопустим|немедленно\s+останов|"
    r"остановить\s+двигатель|прекратить\s+эксплуатаци|не\s+эксплуатир|остановк\w*\s+двигател",
    re.IGNORECASE,
)


def _permission_supported(text: str, st: RunState) -> bool:
    """Ссылается ли ответ хотя бы на одну страницу, где написан запрет или требование остановки."""
    lib = get_library()
    for n in re.findall(r"\[(\d{1,2})\]", text or ""):
        n = int(n)
        if n in st.sources and _PROHIBITION.search(lib.page(st.sources[n].doc_id, st.sources[n].page).text):
            return True
    return False


def _check_permission_claims(text: str, st: RunState, vehicle: dict) -> str:
    """«Можно ли эксплуатировать/перегнать» — только с опорой на требование руководства.

    Строка о допустимости эксплуатации остаётся, если на странице, на которую она ссылается, есть
    запрет или требование остановки. Иначе она заменяется решением о выпуске по правилам парка из вердикта
    с пометкой, что это правило парка, а не требование руководства.
    """
    lib = get_library()
    out, replaced = [], False
    for line in text.split("\n"):
        if _PERMIT_TOPIC.search(line) and _PERMIT_VERDICT.search(line):
            cited = [int(n) for n in re.findall(r"\[(\d{1,2})\]", line) if int(n) in st.sources]
            supported = any(_PROHIBITION.search(lib.page(st.sources[n].doc_id, st.sources[n].page).text)
                            for n in cited)
            if not supported:
                if not replaced:
                    out.append(_fleet_rule_line(st, vehicle))
                    replaced = True
                continue
        out.append(line)
    return "\n".join(out)


def _fleet_rule_line(st: RunState, vehicle: dict) -> str:
    from app.verdict import build_verdict

    session = next((s for s in vehicle.get("sessions", []) if s["session_id"] == st.session_id), None)
    if not session:
        return "Требования о запрете эксплуатации на найденных страницах нет; решение принимает главный механик."
    v = build_verdict(session, vehicle)
    return (f"Требования о запрете эксплуатации на найденных страницах нет. По правилам парка: "
            f"{v['release'].lower()}; решение принимает главный механик.")


def _auto_query(message: str, st: RunState, vehicle: dict) -> str:
    """Запрос для обязательного поиска: вопрос механика плюс тип отклонения текущей проверки."""
    extra = ""
    for s in vehicle.get("sessions", []):
        if s["session_id"] == st.session_id and s.get("anomaly_title"):
            extra = f" {s['anomaly_title']}"
    if re.search(r"своим ходом|перегна|эксплуатир|можно ли ехать|выпускать", message, re.IGNORECASE):
        extra += " эксплуатация двигателя не допускается запрещается"
    return (message + extra).strip()


def _has_real_citation(text: str, st: RunState) -> bool:
    """Ссылка считается, только если источник с таким номером действительно найден в этом диалоге."""
    return any(int(n) in st.sources for n in re.findall(r"\[(\d{1,2})\]", text or ""))


def _needs_manual(message: str, answer: str) -> bool:
    """Технический вопрос, на который модель ответила без поиска по руководству."""
    low = message.lower()
    if "результат диагностики" in low or "заявк" in low:
        return False
    return bool(_TECH.search(message)) or "нет" in answer.lower()


def _answer_event(text: str, st: RunState, vehicle: dict) -> dict:
    lib = get_library()
    g = check_answer(text, {n: (s.doc_id, s.page) for n, s in st.sources.items()}, lib, st.allowed_docs,
                     _masks(st, vehicle), _ml_numbers(st, vehicle))
    out_text = _trim_sections(_clean_observations(_strip_service_notes(g.text), st, vehicle))
    out_text = _check_permission_claims(out_text, st, vehicle)
    if not out_text.strip():
        out_text = (f"В руководствах на {st.engine} подтверждённых сведений по этому вопросу нет. "
                    f"Ответ строится только по документации двигателя выбранного ТС.")
    if _REFUSAL.search(out_text) and len(out_text) < 320:
        out_text = re.sub(r"\s*\[\d{1,2}\]", "", out_text)
    order = []
    for m in re.finditer(r"\[(\d{1,2})\]", out_text):
        n = int(m.group(1))
        if n in st.sources and n not in order:
            order.append(n)
    # перенумерация источников по порядку появления: [1], [2], ...
    mapping = {old: i + 1 for i, old in enumerate(order)}
    out_text = re.sub(r"\[(\d{1,2})\]", lambda m: f"[{mapping[int(m.group(1))]}]" if int(m.group(1)) in mapping else "",
                      out_text)
    out_text = re.sub(r"[ \t]+([.,;:])", r"\1", out_text)
    out_text = re.sub(r"[ \t]{2,}", " ", out_text)
    sources = []
    for old in order:
        s = st.sources[old]
        sources.append({"n": mapping[old], "doc_id": s.doc_id, "designation": s.designation,
                        "title": lib.manuals[s.doc_id].title, "pdf_page": s.page,
                        "terms": sorted(set(g.verified_terms.get(old, []))), "excerpt": s.excerpt[:600]})
    return {"type": "answer", "text": out_text, "sources": sources,
            "guard": {"numbers_checked": g.numbers_checked, "numbers_verified": g.numbers_verified,
                      "removed": [{"text": r.text, "numbers": r.numbers} for r in g.removed],
                      "corrected": g.corrected, "engine_model": st.engine,
                      "documents": [m.designation for m in lib.docs_for_engine(st.engine)]}}


_SERVICE = re.compile(r"\s*[\[(](?:из|по данным|источник:?)\s[^\])]{0,60}(?:get_|search_|prepare_|ML|истори|проверк|результат)[^\])]{0,60}[\])]",
                      re.IGNORECASE)


def _strip_service_notes(text: str) -> str:
    """Служебные пометки модели («[из результата get_diagnosis]») механику не показываются."""
    text = _SERVICE.sub("", text)
    text = re.sub(r"\b(get_diagnosis|search_manual|get_vehicle_history|prepare_ticket|get_fleet_overview)\b", "", text)
    return re.sub(r"[ \t]+([.,;:])", r"\1", text)


_LIMITS = {"наблюдени": 3, "гипотез": 3, "проверк": 4, "возможный ремонт": 3, "ремонт": 3, "ограничени": 1}


def _trim_sections(text: str) -> str:
    """Не больше 3–4 пунктов в разделе: механик читает ответ с телефона."""
    out, section, count = [], "", 0
    for line in text.split("\n"):
        stripped = line.strip()
        h = re.match(r"^(?:#{1,4}\s*|\*\*)([^*:]+)", stripped)
        if h and (stripped.startswith("#") or stripped.startswith("**")) and len(stripped) < 40:
            section, count = h.group(1).strip().lower(), 0
            out.append(line)
            continue
        if re.match(r"^(?:[-•*]|\d{1,2}[.)])\s+", stripped):
            count += 1
            limit = next((v for k, v in _LIMITS.items() if section.startswith(k)), 6)
            if count > limit:
                continue
        out.append(line)
    return "\n".join(out)


def _clean_observations(text: str, st: RunState, vehicle: dict) -> str:
    """В «Наблюдениях» — данные ML и история ТС: ссылки на руководство там не ставятся. Строки с номерами
    проверок, которых нет у ТС или которые названы отклонением, хотя были нормой, заменяются фактами из истории."""
    status = {s["session_id"]: s["status"] for s in vehicle.get("sessions", [])}
    out, section = [], ""
    for line in text.split("\n"):
        h = re.match(r"^\s*(?:#{1,4}\s*|\*\*)([^*:]+)", line)
        if h and (line.strip().startswith("#") or line.strip().startswith("**")):
            section = h.group(1).strip().lower()
        ids = re.findall(r"S-\d{4}", line)
        if ids:
            wrong = [i for i in ids if i != st.session_id and (
                i not in status
                or (re.search(r"отклон|аналогич|повтор|неисправ", line, re.I) and status[i] != "anomaly"))]
            if wrong:
                memory = _memory_line(st, vehicle)
                if memory:
                    out.append(f"- {memory}")
                continue
        if section.startswith("наблюдени"):
            line = re.sub(r"\s*\[\d{1,2}\]", "", line)
        out.append(line)
    return "\n".join(out)


def _memory_line(st: RunState, vehicle: dict) -> str:
    prev = []
    for s in vehicle.get("sessions", []):
        if s["session_id"] == st.session_id:
            break
        if s["status"] == "anomaly":
            prev.append(s)
    if not prev:
        return ""
    ids = ", ".join(f"{p['session_id']} ({(p.get('checked_at') or '')[8:10]}.{(p.get('checked_at') or '')[5:7]})" for p in prev[-3:])
    return f"Ранее отклонения по этому ТС: {ids}."


def _fallback(st: RunState, message: str, reason: str) -> Iterator[dict]:
    """Модель недоступна: инструменты вызываются по смыслу команды, ответ — найденные страницы без генерации."""
    yield {"type": "notice", "text": f"Языковая модель недоступна ({reason}). Показаны данные инструментов."}
    low = message.lower()
    if st.session_id and ("диагност" in low or "результат" in low or "проверк" in low):
        run_tool("get_diagnosis", {"vehicle_id": st.vehicle_id, "session_id": st.session_id}, st)
        for ev in st.events:
            yield ev
        return
    hits = search_manuals(st.engine, message, k=3)
    lines = []
    for h in hits:
        n = st.add_source(h.doc_id, h.page, h.excerpt)
        lines.append(f"Найдено: {h.designation}, стр. {h.page} [{n}]")
    text = "\n".join(lines) or f"В руководстве на {st.engine} этих сведений нет."
    yield _answer_event(text, st, get_fleet().get(st.vehicle_id))
