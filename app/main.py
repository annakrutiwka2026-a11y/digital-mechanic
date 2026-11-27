"""Веб-приложение «Цифровой механик»: API агента и интерфейс механика (React, собранный в frontend/dist)."""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import clients
from app import plate as plate_ocr
from app.agent import loop
from app.agent.llm import budget
from app.agent.tools import fleet_overview
from app.config import ROOT, settings
from app.fleet import get_fleet, trend
from app.knowledge.store import get_library
from app.tickets import TicketError, store as ticket_store, validate
from app.verdict import build_verdict

@asynccontextmanager
async def lifespan(_: FastAPI):
    lib = get_library()
    get_fleet()
    for doc_id in lib.manuals:  # открыть PDF заранее, чтобы первая страница не ждала разбора файла
        if lib.pdf_path(doc_id).is_file():
            lib._pdf(doc_id)
    yield


app = FastAPI(title="Цифровой механик", version="1.0.0", lifespan=lifespan,
              description="AI-агент для диагностики ДВС коммерческого транспорта по результатам НейроДВС.")

_STATS = {"requests": 0, "tokens": 0, "cost_rub": 0.0, "seconds": 0.0, "by_kind": defaultdict(lambda: [0, 0, 0.0])}
_stats_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)
_all_hits: deque = deque()


def _rate_limit(request: Request, limit: int = 40, window: int = 600) -> None:
    """Предел частоты на публичном стенде: на адрес и общий (заголовок адреса можно подделать)."""
    if not settings.public_demo:
        return
    now = time.time()
    while _all_hits and now - _all_hits[0] > 60:
        _all_hits.popleft()
    if len(_all_hits) >= 30:
        raise HTTPException(429, "Стенд перегружен запросами, повторите через минуту")
    _all_hits.append(now)
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0]
    q = _hits[ip]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Слишком много запросов с одного адреса, повторите через несколько минут")
    q.append(now)


@app.get("/api/health")
def health():
    lib = get_library()
    return {"status": "ok", "services": clients.health(), "llm": settings.llm_configured,
            "manual_pages": len(lib.pages), "vectors": lib.embeddings is not None,
            "tickets": ticket_store.count()}


@app.get("/api/vehicles")
def vehicles():
    fleet = get_fleet()
    return {"synthetic": fleet.synthetic, "vehicles": fleet.list()}


@app.get("/api/vehicles/{vehicle_id}")
def vehicle(vehicle_id: str):
    fleet = get_fleet()
    v = fleet.get(vehicle_id)
    if not v:
        raise HTTPException(404, "ТС нет в парке")
    hist = fleet.history(vehicle_id)
    lib = get_library()
    return {"vehicle": fleet.card(v), "history": hist, "trend": trend(hist),
            "tickets": ticket_store.for_vehicle(vehicle_id),
            "manuals": [{"doc_id": m.id, "designation": m.designation, "title": m.title,
                         "pages": lib.page_count.get(m.id, 0)} for m in lib.docs_for_engine(v["engine_model"])]}


@app.get("/api/fleet")
def fleet():
    return fleet_overview()


class ChatIn(BaseModel):
    vehicle_id: str
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    history: list[dict] = []
    mode: str = "mechanic"
    sources: list[dict] = []
    action: str | None = None


@app.post("/api/chat")
def chat(body: ChatIn, request: Request):
    _rate_limit(request)

    def gen():
        kind = "question"
        low = body.message.lower()
        if body.action == "diagnose" or "результат диагностики" in low:
            kind = "diagnosis"
        elif "заявк" in low:
            kind = "ticket"
        tools, answer = [], None
        for ev in loop.run(body.vehicle_id, body.session_id, body.message, body.history, body.mode, body.sources,
                           body.action):
            if ev["type"] == "tool":
                tools.append(ev["name"])
            elif ev["type"] == "answer":
                answer = ev
            if ev["type"] == "usage":
                g = (answer or {}).get("guard", {})
                ticket_store.log({
                    "vehicle_id": body.vehicle_id, "session_id": body.session_id, "kind": kind,
                    "message": body.message, "tools": tools,
                    "sources": [f"{s['designation']}, с. {s['pdf_page']}" for s in (answer or {}).get("sources", [])],
                    "numbers_checked": g.get("numbers_checked", 0), "numbers_verified": g.get("numbers_verified", 0),
                    "removed": len(g.get("removed", [])), "tokens": ev["usage"]["total_tokens"],
                    "cost_rub": ev["usage"]["cost_rub"], "seconds": ev["seconds"]})
                u = ev["usage"]
                with _stats_lock:
                    _STATS["requests"] += 1
                    _STATS["tokens"] += u["total_tokens"]
                    _STATS["cost_rub"] += u["cost_rub"]
                    _STATS["seconds"] += ev["seconds"]
                    k = _STATS["by_kind"][kind]
                    k[0] += 1
                    k[1] += u["total_tokens"]
                    k[2] += u["cost_rub"]
            yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
        yield "data: {\"type\": \"done\"}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class TicketIn(BaseModel):
    vehicle_id: str
    session_id: str
    anomaly_type: str
    conclusion: str
    urgency: str
    operations: list[str]
    spare_parts: list[str] = []
    references: list[dict]


@app.post("/api/tickets")
def submit_ticket(body: TicketIn, request: Request):
    """Отправка подтверждённой механиком заявки в ТОиР. Тип отклонения сверяется с результатом ML."""
    _rate_limit(request, limit=20)
    try:
        t = validate(body.model_dump())
    except TicketError as e:
        raise HTTPException(422, str(e)) from e
    try:
        ml = clients.diagnose(t["vehicle_id"], t["session_id"])
    except clients.ServiceError as e:
        raise HTTPException(502, f"ML-сервис: {e.detail}") from e
    if ml.get("status") != "anomaly" or ml.get("anomaly_type") != t["anomaly_type"]:
        raise HTTPException(422, "Тип отклонения в заявке не совпадает с результатом проверки")
    lib = get_library()
    docs = {m.designation: m.id for m in lib.docs_for_engine(get_fleet().get(t["vehicle_id"])["engine_model"])}
    for r in t["references"]:
        if r["manual"] not in docs:
            raise HTTPException(422, "Ссылка на руководство другого двигателя")
        if r["pdf_page"] > lib.page_count.get(docs[r["manual"]], 0):
            raise HTTPException(422, f"В «{r['manual']}» нет страницы {r['pdf_page']}")
    try:
        res = clients.create_ticket(t)
    except clients.ServiceError as e:
        raise HTTPException(502, f"ТОиР: {e.status} {e.detail}") from e
    rec = ticket_store.add(res["ticket_id"], t)
    ticket_store.log({"vehicle_id": t["vehicle_id"], "session_id": t["session_id"], "kind": "ticket_sent",
                      "message": t["conclusion"], "tools": ["ТОиР POST /tickets"],
                      "sources": [f"{r['manual']}, с. {r['pdf_page']}" for r in t["references"]],
                      "ticket_id": res["ticket_id"]})
    return {"ticket_id": res["ticket_id"], "status": res.get("status"), "record": rec, "payload": t}


@app.get("/api/diagnosis/{vehicle_id}/{session_id}")
def diagnosis(vehicle_id: str, session_id: str):
    """Вердикт без модели (F2): показывается сразу, разбор агента приходит следом."""
    fleet = get_fleet()
    v = fleet.get(vehicle_id)
    if not v:
        raise HTTPException(404, "ТС нет в парке")
    try:
        ml = clients.diagnose(vehicle_id, session_id)
    except clients.ServiceError as e:
        raise HTTPException(e.status or 502, e.detail) from e
    hist = fleet.history(vehicle_id, session_id)
    return {"verdict": build_verdict(ml, v), "trend": trend(hist), "history": hist,
            "tickets": ticket_store.for_vehicle(vehicle_id)}


@app.get("/api/pages/{doc_id}/{page}.webp")
def page_image(doc_id: str, page: int):
    lib = get_library()
    if doc_id not in lib.manuals or not (1 <= page <= lib.page_count.get(doc_id, 0)):
        raise HTTPException(404, "нет такой страницы")
    if not lib.pdf_path(doc_id).is_file():
        raise HTTPException(404, "PDF не загружен")
    data = lib.render_page(doc_id, page)
    return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/pages/{doc_id}/{page}")
def page_info(doc_id: str, page: int, terms: str = ""):
    lib = get_library()
    rec = lib.page(doc_id, page)
    if not rec:
        raise HTTPException(404, "нет такой страницы")
    m = lib.manuals[doc_id]
    term_list = [t for t in terms.split("|") if t.strip()][:12]
    boxes = lib.find_boxes(doc_id, page, term_list) if lib.pdf_path(doc_id).is_file() else []
    return {"doc_id": doc_id, "designation": m.designation, "title": m.title, "pdf_page": page,
            "pages": lib.page_count.get(doc_id), "boxes": boxes, "text": rec.text[:6000]}


@app.post("/api/plate")
async def plate(request: Request):
    """Фото госномера → распознанный номер и ТС парка (шаг 1 описания процессов). Механик подтверждает выбор."""
    _rate_limit(request, limit=20)
    data = await request.body()
    if not data or len(data) > 6_000_000:
        raise HTTPException(413, "Нужно фото до 6 МБ")
    try:
        plates = plate_ocr.recognize(data, request.headers.get("content-type", "image/jpeg"))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Распознавание недоступно: {type(e).__name__}") from e
    return {"recognized": plates, "matches": plate_ocr.match(plates)}


@app.get("/api/journal")
def journal(limit: int = 50):
    """Журнал действий агента для главного механика и аудита."""
    return {"entries": ticket_store.journal(min(max(limit, 1), 200))}


@app.get("/api/stats")
def stats():
    with _stats_lock:
        by_kind = {k: {"requests": v[0], "tokens": v[1], "cost_rub": round(v[2], 3),
                       "avg_tokens": round(v[1] / v[0]) if v[0] else 0,
                       "avg_cost_rub": round(v[2] / v[0], 3) if v[0] else 0}
                   for k, v in _STATS["by_kind"].items()}
        return {"requests": _STATS["requests"], "tokens": _STATS["tokens"],
                "cost_rub": round(_STATS["cost_rub"], 3), "by_kind": by_kind,
                "price_in_per_1k_rub": settings.price_in_per_1k_rub,
                "price_out_per_1k_rub": settings.price_out_per_1k_rub,
                "tokens_today": budget.used, "model": settings.llm_model.split("/")[-2:] if settings.llm_model else None}


DIST = ROOT / "frontend" / "dist"
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}")
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    f = DIST / path
    if path and f.is_file() and DIST in f.resolve().parents:
        return FileResponse(f)
    index = DIST / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Интерфейс не собран: выполните npm run build в frontend/"}, status_code=503)
