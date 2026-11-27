import { useEffect, useState } from "react";
import { api } from "../api";
import type { Check, FleetRow, JournalEntry, TicketRecord, Trend } from "../types";
import { STATUS_LABEL, date, dateShort, num } from "../format";
import { Plate } from "./Plate";
import { TrendChart } from "./TrendChart";

const LEVELS: { key: FleetRow["level"]; label: string; tone: string }[] = [
  { key: "карантин", label: "Карантин", tone: "bad" },
  { key: "требует внимания", label: "Внимание", tone: "warn" },
  { key: "норма", label: "Норма", tone: "ok" },
];
const TONE: Record<string, string> = { "карантин": "bad", "требует внимания": "warn", "норма": "ok" };

/** Главный механик (B3): сводка по парку, приоритетный список, история по нажатию. */
export function FleetView({ openMechanic }: { openMechanic: (vehicleId: string) => void }) {
  const [data, setData] = useState<{ counts: Record<string, number>; vehicles: FleetRow[] } | null>(null);
  const [level, setLevel] = useState<FleetRow["level"] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [card, setCard] = useState<{ history: Check[]; trend: Trend; tickets: TicketRecord[] } | null>(null);
  const [error, setError] = useState("");
  const [journal, setJournal] = useState<JournalEntry[]>([]);

  useEffect(() => {
    api.fleet().then(setData).catch((e) => setError(String(e)));
    api.journal().then((r) => setJournal(r.entries)).catch(() => setJournal([]));
  }, []);

  useEffect(() => {
    if (!selected) return;
    setCard(null);
    api.vehicle(selected).then((r) => setCard({ history: r.history, trend: r.trend, tickets: r.tickets })).catch(() => undefined);
  }, [selected]);

  if (error) return <p className="v-flag injection">Сводка недоступна: {error}</p>;
  if (!data) return <div className="working"><span className="dots"><i /><i /><i /></span>Сводка по парку</div>;

  const rows = data.vehicles.filter((r) => (level ? r.level === level : r.level !== "норма"));
  const sel = data.vehicles.find((r) => r.vehicle_id === selected);

  return (
    <div className="park">
      <div className="park-counts" role="tablist">
        {LEVELS.map((l) => (
          <button key={l.key} type="button" role="tab" aria-selected={level === l.key}
            className={`pc ${l.tone}${level === l.key ? " on" : ""}`} onClick={() => setLevel(level === l.key ? null : l.key)}>
            <b>{data.counts[l.key] ?? 0}</b><span>{l.label}</span>
          </button>
        ))}
      </div>
      <div className="park-grid">
        <ul className="plist">
          {rows.map((r) => (
            <li key={r.vehicle_id}>
              <button type="button" className={`prow ${TONE[r.level]}${r.vehicle_id === selected ? " on" : ""}`} onClick={() => setSelected(r.vehicle_id)}>
                <Plate id={r.vehicle_id} size="s" />
                <span className="prow-main">
                  <span className="prow-reason">{r.reason || STATUS_LABEL[r.status]}</span>
                  <span className="prow-sub">{r.model || r.make} · {r.engine_model} · {dateShort(r.checked_at)}</span>
                </span>
                <span className="prow-score">
                  <b>{num(r.anomaly_score)}</b>
                  {r.trend === "рост" && <i className="up" title="рост score" />}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {sel && (
          <aside className="pcard">
            <div className="pcard-head">
              <Plate id={sel.vehicle_id} size="m" />
              <button type="button" className="x" onClick={() => setSelected(null)} aria-label="Закрыть" />
            </div>
            <div className="pcard-sub">{sel.garage_no} · {sel.make} {sel.model ?? ""} · {sel.engine_model}</div>
            <div className={`pcard-level ${TONE[sel.level]}`}>{sel.level}</div>
            <div className="pcard-reason">{sel.reason}</div>
            {card && (
              <>
                <TrendChart checks={card.history} current={sel.last_session_id} />
                <table className="ptable">
                  <tbody>
                    {[...card.history].reverse().map((h) => (
                      <tr key={h.session_id}>
                        <td>{date(h.checked_at)}</td>
                        <td className={h.status}>{h.anomaly_title || STATUS_LABEL[h.status]}</td>
                        <td className="r">{num(h.anomaly_score)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {card.tickets.length > 0 && (
                  <div className="v-tickets">{card.tickets.map((t) => <span key={t.ticket_id}>{t.ticket_id} · {date(t.created_at)}</span>)}</div>
                )}
              </>
            )}
            <button type="button" className="go" onClick={() => openMechanic(sel.vehicle_id)}>Открыть у механика</button>
          </aside>
        )}
      </div>
      {journal.length > 0 && (
        <section className="journal">
          <h3>Журнал агента</h3>
          <ul>
            {journal.map((j, i) => (
              <li key={i}>
                <span className="j-time">{new Date(j.at).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</span>
                <Plate id={j.vehicle_id} size="s" />
                <span className="j-main">
                  <span className="j-msg">{j.ticket_id ? `Заявка ${j.ticket_id} отправлена в ТОиР` : j.message}</span>
                  <span className="j-sub">
                    {j.sources.length > 0 ? j.sources.slice(0, 3).join("; ") : "без ссылок на руководство"}
                    {j.numbers_checked > 0 ? ` · цифры ${j.numbers_verified}/${j.numbers_checked}` : ""}
                    {j.tokens > 0 ? ` · ${j.cost_rub.toFixed(2).replace(".", ",")} ₽` : ""}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
