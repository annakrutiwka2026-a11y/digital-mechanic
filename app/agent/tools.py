"""Инструменты агента (F5): диагностика, поиск по руководствам, история ТС, черновик заявки, сводка парка.

Каждый инструмент — отдельная функция с описанием для модели. Модель сама решает, какой вызвать.
Отправка заявки в ТОиР инструментом не является: она выполняется только после подтверждения механика (F7).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from app import clients
from app.fleet import classify, get_fleet, trend
from app.knowledge.search import engine_codes, search_manuals
from app.knowledge.store import get_library
from app.knowledge.text import tokens
from app.tickets import store as ticket_store
from app.verdict import build_verdict

TOOL_SPECS = [
    {"type": "function", "function": {
        "name": "get_diagnosis",
        "description": "Получить результат акустической проверки двигателя из ML-сервиса НейроДВС по госномеру и номеру "
                       "проверки. Возвращает статус (норма, отклонение, сбой проверки), тип отклонения, уверенность, "
                       "качество записи, а также историю проверок этого ТС.",
        "parameters": {"type": "object", "properties": {
            "vehicle_id": {"type": "string", "description": "Госномер ТС латиницей"},
            "session_id": {"type": "string", "description": "Номер проверки, например S-0005"}},
            "required": ["vehicle_id", "session_id"]}}},
    {"type": "function", "function": {
        "name": "search_manual",
        "description": "Найти в руководствах на двигатель выбранного ТС процедуры, нормативы, допуски, моменты затяжки, "
                       "признаки и причины неисправностей. Возвращает фрагменты страниц с номерами источников [n]. "
                       "Запрос пишется терминами руководства по ремонту.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Что найти в руководстве"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_vehicle_history",
        "description": "История проверок выбранного ТС и созданных по нему заявок на дефектовку.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "prepare_ticket",
        "description": "Подготовить черновик заявки на дефектовку для ТОиР по последнему результату проверки. "
                       "Механик проверит черновик и подтвердит отправку. Работы и запчасти берутся из руководства, "
                       "к каждой работе указываются источники [n] из результатов search_manual.",
        "parameters": {"type": "object", "properties": {
            "conclusion": {"type": "string", "description": "Диагноз одной-двумя фразами"},
            "operations": {"type": "array", "items": {"type": "string"}, "description": "Работы по руководству"},
            "spare_parts": {"type": "array", "items": {"type": "string"}, "description": "Запчасти по руководству, может быть пустым"},
            "source_ids": {"type": "array", "items": {"type": "integer"}, "description": "Номера источников [n]"}},
            "required": ["conclusion", "operations", "source_ids"]}}},
    {"type": "function", "function": {
        "name": "get_fleet_overview",
        "description": "Сводка по парку для главного механика: сколько машин в норме, требуют внимания, в карантине, "
                       "и приоритетный список машин с причинами.",
        "parameters": {"type": "object", "properties": {}}}},
]


@dataclass
class Source:
    n: int
    doc_id: str
    page: int
    designation: str
    excerpt: str


@dataclass
class RunState:
    vehicle_id: str
    session_id: str | None
    engine: str
    sources: dict[int, Source] = field(default_factory=dict)
    diagnosis: dict | None = None
    verdict: dict | None = None
    draft: dict | None = None
    events: list[dict] = field(default_factory=list)

    def add_source(self, doc_id: str, page: int, excerpt: str) -> int:
        for s in self.sources.values():
            if s.doc_id == doc_id and s.page == page:
                if len(excerpt) > len(s.excerpt):
                    s.excerpt = excerpt
                return s.n
        n = len(self.sources) + 1
        m = get_library().manuals[doc_id]
        self.sources[n] = Source(n, doc_id, page, m.designation, excerpt)
        return n

    @property
    def allowed_docs(self) -> set[str]:
        return {m.id for m in get_library().docs_for_engine(self.engine)}


def run_tool(name: str, args: dict, st: RunState) -> dict:
    fn = _TOOLS.get(name)
    if not fn:
        return {"error": f"нет инструмента {name}"}
    try:
        return fn(args or {}, st)
    except clients.ServiceError as e:
        return {"error": f"{e.service}: {e.detail}", "status_code": e.status}


def _get_diagnosis(args: dict, st: RunState) -> dict:
    fleet = get_fleet()
    vehicle_id = (args.get("vehicle_id") or st.vehicle_id).strip()
    session_id = (args.get("session_id") or st.session_id or "").strip()
    vehicle = fleet.get(vehicle_id)
    if not vehicle:
        return {"error": f"ТС {vehicle_id} нет в парке"}
    if vehicle_id != st.vehicle_id:
        return {"error": "Агент работает с выбранным ТС. Выберите другое ТС в списке."}
    ml = clients.diagnose(vehicle_id, session_id)
    st.diagnosis = ml
    st.session_id = session_id
    verdict = build_verdict(ml, vehicle)
    st.verdict = verdict
    hist = fleet.history(vehicle_id, session_id)
    tr = trend(hist)
    tickets = ticket_store.for_vehicle(vehicle_id)
    st.events.append({"type": "verdict", "verdict": verdict, "trend": tr,
                      "history": [_short(s) for s in hist], "tickets": tickets})
    out = {k: verdict[k] for k in ("status", "headline", "summary", "release", "risk", "reliability",
                                   "anomaly_type", "anomaly_title", "anomaly_score", "confidence",
                                   "signal_quality", "description", "model_version")}
    out["engine_model"] = st.engine
    out["previous_checks"] = [_short(s) for s in hist[:-1]][-4:]
    out["trend_anomaly_score"] = f"{tr['direction']}: {tr.get('series', '')}".strip(": ")
    prev_anom = [s for s in hist[:-1] if s["status"] == "anomaly"]
    if prev_anom:
        p = prev_anom[-1]
        out["memory"] = ("Ранее отклонения по этому ТС: " + ", ".join(
            f"{x['session_id']} ({x['anomaly_type']} «{x['anomaly_title']}», score {x['anomaly_score']})"
            for x in prev_anom[-3:]) + ". Если упоминаешь историю, перепиши эту строку без изменений.")
    out["tickets_for_vehicle"] = [{k: t[k] for k in ("ticket_id", "anomaly_type", "created_at")} for t in tickets]
    if verdict.get("flags"):
        out["warnings"] = [f["text"] for f in verdict["flags"]]
    if verdict["status"] == "anomaly":
        out["next_step"] = (f"Объяснение отклонения «{verdict['anomaly_title']}» строится только по руководству на "
                            f"{st.engine}: найди инструментом search_manual признаки и причины, затем порядок проверки "
                            f"и нормативы — запросы сформулируй сам, терминами руководства.")
    elif verdict["status"] == "check_failed":
        out["context"] = "Запись непригодна: выводов о двигателе нет, нужна повторная запись."
    else:
        out["context"] = "Отклонений нет. Если ранее были отклонения или заявки, их стоит сравнить с этим результатом."
    return out


def _short(s: dict) -> dict:
    return {"session_id": s["session_id"], "checked_at": s.get("checked_at"), "status": s["status"],
            "anomaly_type": s.get("anomaly_type"), "anomaly_title": s.get("anomaly_title"),
            "anomaly_score": s.get("anomaly_score"), "confidence": s.get("confidence"),
            "signal_quality": s.get("signal_quality")}


def _search_manual(args: dict, st: RunState) -> dict:
    query = (args.get("query") or "").strip()
    if not query:
        return {"error": "пустой запрос"}
    hits = search_manuals(st.engine, query, k=int(args.get("k") or 5))
    results = []
    for h in hits:
        n = st.add_source(h.doc_id, h.page, h.excerpt)
        item = {"source": n, "document": h.designation, "pdf_page": h.page, "text": h.excerpt}
        mods = engine_codes(get_library().page(h.doc_id, h.page).text)
        if len(mods) > 1:
            item["modifications_on_page"] = mods
        results.append(item)
    st.events.append({"type": "search", "query": query,
                      "pages": [{"source": r["source"], "document": r["document"], "pdf_page": r["pdf_page"]}
                                for r in results]})
    docs = ", ".join(m.designation for m in get_library().docs_for_engine(st.engine))
    return {"engine_model": st.engine, "documents": docs, "results": results,
            "rule": "Факты и числа брать только из этих фрагментов, после каждого факта ставить [source]. "
                    "Если ответа во фрагментах нет, так и сказать. Если на странице несколько модификаций "
                    f"(modifications_on_page), значения в таблице идут по столбцам в этом порядке: бери столбец "
                    f"{st.engine}."}


def _get_vehicle_history(args: dict, st: RunState) -> dict:
    fleet = get_fleet()
    hist = fleet.history(st.vehicle_id)
    tr = trend(hist)
    tickets = ticket_store.for_vehicle(st.vehicle_id)
    st.events.append({"type": "history", "history": [_short(s) for s in hist], "trend": tr, "tickets": tickets})
    return {"vehicle_id": st.vehicle_id, "engine_model": st.engine, "checks": [_short(s) for s in hist],
            "trend_anomaly_score": tr, "tickets": tickets}


def _prepare_ticket(args: dict, st: RunState) -> dict:
    if not st.session_id:
        return {"error": "Сначала нужен результат проверки"}
    ml = st.diagnosis or clients.diagnose(st.vehicle_id, st.session_id)
    st.diagnosis = ml
    vehicle = get_fleet().get(st.vehicle_id)
    verdict = st.verdict or build_verdict(ml, vehicle)
    if ml.get("status") != "anomaly":
        reason = ("при сбое проверки нужна повторная запись" if ml.get("status") == "check_failed"
                  else "по проверке отклонений нет")
        return {"error": f"Заявка на дефектовку формируется только по результату «отклонение»: {reason}."}
    ids = [int(x) for x in args.get("source_ids") or [] if str(x).isdigit() and int(x) in st.sources]
    refs = []
    for n in ids:
        s = st.sources[n]
        if s.doc_id in st.allowed_docs:
            refs.append({"manual": s.designation, "pdf_page": s.page, "source": n, "doc_id": s.doc_id})
    if not refs:
        return {"error": "Нет ссылок на руководство. Сначала найди работы и запчасти через search_manual."}
    pages_text = " ".join(get_library().page(r["doc_id"], r["pdf_page"]).text for r in refs)
    page_stems = set(tokens(pages_text))
    operations = [_clean(x) for x in args.get("operations") or [] if _clean(x)]
    parts = [_clean(x) for x in args.get("spare_parts") or [] if _clean(x)]
    if not operations:
        return {"error": "Нужен хотя бы один пункт работ"}
    draft = {
        "vehicle_id": st.vehicle_id,
        "session_id": st.session_id,
        "anomaly_type": ml["anomaly_type"],
        "conclusion": _clean(args.get("conclusion") or "") or f"{ml.get('anomaly_title')}: требуется дефектовка",
        "urgency": verdict.get("urgency") or "medium",
        "operations": operations,
        "spare_parts": parts,
        "references": [{"manual": r["manual"], "pdf_page": r["pdf_page"]} for r in refs],
        "checks": {
            "operations": [_grounded(x, page_stems) for x in operations],
            "spare_parts": [_grounded(x, page_stems) for x in parts],
        },
        "source_ids": [r["source"] for r in refs],
        "duplicate_of": [t["ticket_id"] for t in ticket_store.for_vehicle(st.vehicle_id)
                         if t["anomaly_type"] == ml["anomaly_type"]],
    }
    st.draft = draft
    st.events.append({"type": "ticket_draft", "draft": draft})
    return {"draft_ready": True, "urgency": draft["urgency"], "operations": len(operations),
            "references": len(refs), "duplicate_of": draft["duplicate_of"],
            "note": "Черновик показан механику. Заявка уйдёт в ТОиР после его подтверждения."}


def _grounded(text: str, page_stems: set[str]) -> bool:
    words = [t for t in tokens(text) if not t[0].isdigit()]
    if not words:
        return True
    return sum(1 for w in words if w in page_stems) / len(words) >= 0.5


def _clean(x: str) -> str:
    x = re.sub(r"\[\d+\]", "", str(x)).strip(" .;-•\n\t")
    return re.sub(r"\s+", " ", x)


def _get_fleet_overview(args: dict, st: RunState) -> dict:
    data = fleet_overview()
    st.events.append({"type": "fleet", "overview": data})
    return {"counts": data["counts"], "priority": data["vehicles"][:10]}


def fleet_overview() -> dict:
    fleet = get_fleet()
    rows = []
    for v in fleet.vehicles.values():
        if not v["sessions"]:
            continue
        last = v["sessions"][-1]
        c = classify(last, v["sessions"])
        rows.append({"vehicle_id": v["vehicle_id"], "garage_no": v.get("garage_no"), "make": v.get("make"),
                     "model": v.get("model"), "engine_model": v.get("engine_model"),
                     "last_session_id": last["session_id"], "checked_at": last.get("checked_at"),
                     "status": last["status"], "anomaly_type": last.get("anomaly_type"),
                     "anomaly_title": last.get("anomaly_title"), "anomaly_score": last.get("anomaly_score"),
                     "confidence": last.get("confidence"), "level": c["level"], "reason": c["reason"],
                     "priority": c["priority"], "trend": c["trend"]["direction"],
                     "tickets": len(ticket_store.for_vehicle(v["vehicle_id"]))})
    order = {"карантин": 0, "требует внимания": 1, "норма": 2}
    rows.sort(key=lambda r: (order[r["level"]], -r["priority"], r["vehicle_id"]))
    counts = {k: sum(1 for r in rows if r["level"] == k) for k in ("норма", "требует внимания", "карантин")}
    return {"counts": counts, "vehicles": rows}


_TOOLS = {
    "get_diagnosis": _get_diagnosis,
    "search_manual": _search_manual,
    "get_vehicle_history": _get_vehicle_history,
    "prepare_ticket": _prepare_ticket,
    "get_fleet_overview": _get_fleet_overview,
}


def tool_result_message(call_id: str, name: str, result: dict) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "name": name,
            "content": json.dumps(result, ensure_ascii=False)[:14000]}
