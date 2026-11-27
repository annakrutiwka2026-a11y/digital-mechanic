"""Заявки на дефектовку: проверка по контракту ТОиР, отправка после подтверждения механика, история по ТС (B1).

ТОиР списка заявок не отдаёт, поэтому приложение хранит свою историю в SQLite (DB_PATH)."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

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
        with self._conn() as c:
            c.execute("""create table if not exists tickets (
                ticket_id text, vehicle_id text, session_id text, anomaly_type text, urgency text,
                created_at text, payload text)""")

    def _conn(self):
        return sqlite3.connect(self.path, timeout=5)

    def add(self, ticket_id: str, ticket: dict) -> dict:
        rec = {"ticket_id": ticket_id, "vehicle_id": ticket["vehicle_id"], "session_id": ticket["session_id"],
               "anomaly_type": ticket["anomaly_type"], "urgency": ticket["urgency"],
               "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
        with self.lock, self._conn() as c:
            c.execute("insert into tickets values (?,?,?,?,?,?,?)",
                      (rec["ticket_id"], rec["vehicle_id"], rec["session_id"], rec["anomaly_type"],
                       rec["urgency"], rec["created_at"], json.dumps(ticket, ensure_ascii=False)))
        return rec

    def for_vehicle(self, vehicle_id: str) -> list[dict]:
        with self.lock, self._conn() as c:
            rows = c.execute("select ticket_id, vehicle_id, session_id, anomaly_type, urgency, created_at, payload "
                             "from tickets where vehicle_id=? order by created_at", (vehicle_id,)).fetchall()
        out = []
        for r in rows:
            payload = json.loads(r[6])
            out.append({"ticket_id": r[0], "vehicle_id": r[1], "session_id": r[2], "anomaly_type": r[3],
                        "urgency": r[4], "created_at": r[5], "conclusion": payload.get("conclusion")})
        return out

    def count(self) -> int:
        with self.lock, self._conn() as c:
            return c.execute("select count(*) from tickets").fetchone()[0]


store = TicketStore()
