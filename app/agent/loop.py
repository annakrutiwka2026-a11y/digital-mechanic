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
from app.knowledge.text import canonical_number, tokens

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
    masks += ["ЯМЗ", "ЗМЗ", "НейроДВС", "mock-v1", "F01", "F14"]
    return masks


def _ml_numbers(st: RunState, vehicle: dict) -> set[str]:
    nums: set[str] = set()
    for s in vehicle.get("sessions", []):
        for k in ("anomaly_score", "confidence"):
            v = s.get(k)
            if v is not None:
                nums.add(canonical_number(f"{v}"))
                nums.add(str(int(round(v * 100))))
        for m in re.findall(r"\d+(?:[.,]\d+)?", s.get("description") or ""):
            nums.add(canonical_number(m))
    nums.add(str(len(vehicle.get("sessions", []))))
    return nums


def run(vehicle_id: str, session_id: str | None, message: str, history: list[dict], mode: str = "mechanic",
        known_sources: list[dict] | None = None) -> Iterator[dict]:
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
    try:
        for step in range(MAX_STEPS):
            msg = llm.chat(messages, TOOL_SPECS, usage)
            calls = msg.get("tool_calls") or []
            if not calls:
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
        if not searched and not st.sources and _needs_manual(message, final):
            # Правило агента: «в руководстве нет» допустимо только после поиска по руководству.
            yield {"type": "tool", "name": "search_manual", "args": {"query": message}}
            before = len(st.events)
            result = run_tool("search_manual", {"query": message}, st)
            for ev in st.events[before:]:
                yield ev
            messages.append({"role": "assistant", "content": "", "tool_calls": [
                {"id": "auto_search", "type": "function",
                 "function": {"name": "search_manual", "arguments": json.dumps({"query": message}, ensure_ascii=False)}}]})
            messages.append(tool_result_message("auto_search", "search_manual", result))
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
    out_text = _auto_cite(g.text, st)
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


def _auto_cite(text: str, st: RunState) -> str:
    """Пункты без ссылки получают ссылку на страницу, с которой совпадают по словам (не меньше 60 %)."""
    if not st.sources:
        return text
    lib = get_library()
    page_stems = {n: set(tokens(lib.page(s.doc_id, s.page).text)) for n, s in st.sources.items()}
    out = []
    for line in text.split("\n"):
        core = line.strip()
        if (not core or re.search(r"\[\d{1,2}\]", core) or core.startswith(("**", "#"))
                or len(core) < 25):
            out.append(line)
            continue
        words = [w for w in tokens(core) if not w[0].isdigit()]
        best, best_share = None, 0.0
        for n, stems in page_stems.items():
            share = sum(1 for w in words if w in stems) / max(1, len(words))
            if share > best_share:
                best, best_share = n, share
        out.append(line + f" [{best}]" if best and best_share >= 0.6 and len(words) >= 4 else line)
    return "\n".join(out)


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
