"""Заявки на дефектовку: проверка по контракту ТОиР, отправка после подтверждения механика, история по ТС (B1).

ТОиР списка заявок не отдаёт, поэтому приложение хранит свою историю в SQLite (DB_PATH)."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

from app import state
from app.config import settings

URGENCY = ("low", "medium", "high")


class TicketError(ValueError):
    pass


def validate(ticket: dict) -> dict:
    """Проверка по разделу 5 ТЗ до отправки: все поля обязательны, списки непустые, страницы от 1."""
    t = {
        "vehicle_id": str(ticket.get("vehicle_id") or "").strip(),
        "session_id": str(ticket.get("session_id") or "").strip(),
        "anomaly_type": str(ticket.get("anomaly_type") or "").strip(),
        "conclusion": str(ticket.get("conclusion") or "").strip(),
        "urgency": str(ticket.get("urgency") or "").strip(),
        "operations": [str(x).strip() for x in ticket.get("operations") or [] if str(x).strip()],
        "spare_parts": [str(x).strip() for x in ticket.get("spare_parts") or [] if str(x).strip()],
        "references": [],
    }
    for r in ticket.get("references") or []:
        try:
            page = int(r.get("pdf_page"))
        except (TypeError, ValueError):
            raise TicketError("номер страницы должен быть целым числом") from None
        manual = str(r.get("manual") or "").strip()
        if manual and page >= 1:
            t["references"].append({"manual": manual, "pdf_page": page})
    import re

    if not t["vehicle_id"] or not t["session_id"]:
        raise TicketError("нет ТС или проверки")
    if not re.fullmatch(r"F(0[1-9]|1[0-4])", t["anomaly_type"]):
        raise TicketError("тип отклонения должен быть кодом F01…F14 из результата проверки")
    if not t["conclusion"]:
        raise TicketError("нужен диагноз")
    if t["urgency"] not in URGENCY:
        raise TicketError("приоритет: low, medium или high")
    if not t["operations"]:
        raise TicketError("нужна хотя бы одна работа")
    if not t["references"]:
        raise TicketError("нужна хотя бы одна ссылка на руководство")
    return t


class TicketStore:
    def __init__(self, path=None):
        self.path = path or settings.db_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self._init_tables(self._conn())

    def _conn(self):
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._init_tables(sqlite3.connect(self.path, timeout=5))
        return sqlite3.connect(self.path, timeout=5)

    @staticmethod
    def _init_tables(c) -> None:
        with c:
            c.execute("""create table if not exists tickets (
                ticket_id text, vehicle_id text, session_id text, anomaly_type text, urgency text,
                created_at text, payload text)""")
            c.execute("""create table if not exists journal (
                at text, vehicle_id text, session_id text, kind text, message text, tools text,
                sources text, numbers_checked integer, numbers_verified integer, removed integer,
                tokens integer, cost_rub real, seconds real, ticket_id text)""")

    def add(self, ticket_id: str, ticket: dict) -> dict:
        rec = {"ticket_id": ticket_id, "vehicle_id": ticket["vehicle_id"], "session_id": ticket["session_id"],
               "anomaly_type": ticket["anomaly_type"], "urgency": ticket["urgency"],
               "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
        with self.lock, self._conn() as c:
            c.execute("insert into tickets values (?,?,?,?,?,?,?)",
                      (rec["ticket_id"], rec["vehicle_id"], rec["session_id"], rec["anomaly_type"],
                       rec["urgency"], rec["created_at"], json.dumps(ticket, ensure_ascii=False)))
        if state.enabled():
            try:
                state.put(state.ticket_key(rec["vehicle_id"], rec["ticket_id"]),
                          {**rec, "conclusion": ticket.get("conclusion")})
            except Exception:  # noqa: BLE001 — заявка уже принята ТОиР; потеря копии в журнале не должна ронять ответ
                pass
        return rec

    def for_vehicle(self, vehicle_id: str) -> list[dict]:
        if state.enabled():
            try:
                recs = state.read_many(state.list_keys(f"tickets/{vehicle_id}/", 100))
                return sorted(recs, key=lambda r: r.get("created_at", ""))
            except Exception:  # noqa: BLE001
                pass
        with self.lock, self._conn() as c:
            rows = c.execute("select ticket_id, vehicle_id, session_id, anomaly_type, urgency, created_at, payload "
                             "from tickets where vehicle_id=? order by created_at", (vehicle_id,)).fetchall()
        out = []
        for r in rows:
            payload = json.loads(r[6])
            out.append({"ticket_id": r[0], "vehicle_id": r[1], "session_id": r[2], "anomaly_type": r[3],
                        "urgency": r[4], "created_at": r[5], "conclusion": payload.get("conclusion")})
        return out

    def log(self, rec: dict) -> None:
        """Журнал действий агента: запрос, вызванные инструменты, страницы-источники, проверка цифр, расход."""
        if state.enabled():
            try:
                at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
                state.put(state.journal_key(), {**rec, "at": at})
                return
            except Exception:  # noqa: BLE001
                pass
        with self.lock, self._conn() as c:
            c.execute("insert into journal values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"), rec.get("vehicle_id"),
                rec.get("session_id"), rec.get("kind"), (rec.get("message") or "")[:300],
                json.dumps(rec.get("tools") or [], ensure_ascii=False),
                json.dumps(rec.get("sources") or [], ensure_ascii=False), rec.get("numbers_checked", 0),
                rec.get("numbers_verified", 0), rec.get("removed", 0), rec.get("tokens", 0),
                rec.get("cost_rub", 0.0), rec.get("seconds", 0.0), rec.get("ticket_id")))

    def journal(self, limit: int = 50) -> list[dict]:
        if state.enabled():
            try:
                recs = state.read_many(state.list_keys("journal/", limit))
                keys = ("at", "vehicle_id", "session_id", "kind", "message", "tools", "sources", "numbers_checked",
                        "numbers_verified", "removed", "tokens", "cost_rub", "seconds", "ticket_id")
                return [{k: r.get(k, [] if k in ("tools", "sources") else 0 if k in (
                    "numbers_checked", "numbers_verified", "removed", "tokens", "cost_rub", "seconds") else None)
                    for k in keys} for r in recs]
            except Exception:  # noqa: BLE001
                pass
        with self.lock, self._conn() as c:
            rows = c.execute("select at, vehicle_id, session_id, kind, message, tools, sources, numbers_checked, "
                             "numbers_verified, removed, tokens, cost_rub, seconds, ticket_id from journal "
                             "order by at desc limit ?", (limit,)).fetchall()
        keys = ("at", "vehicle_id", "session_id", "kind", "message", "tools", "sources", "numbers_checked",
                "numbers_verified", "removed", "tokens", "cost_rub", "seconds", "ticket_id")
        out = []
        for r in rows:
            d = dict(zip(keys, r))
            d["tools"] = json.loads(d["tools"] or "[]")
            d["sources"] = json.loads(d["sources"] or "[]")
            out.append(d)
        return out

    def count(self) -> int:
        with self.lock, self._conn() as c:
            return c.execute("select count(*) from tickets").fetchone()[0]


store = TicketStore()
