import { useEffect, useState } from "react";
import { api } from "../api";
import type { Check, FleetRow, TicketRecord, Trend } from "../types";
import { STATUS_LABEL, date, num } from "../format";
import { TrendChart } from "./TrendChart";

const LEVELS: FleetRow["level"][] = ["карантин", "требует внимания", "норма"];
const LEVEL_CLASS: Record<string, string> = { "карантин": "bad", "требует внимания": "warn", "норма": "ok" };

/** Режим главного механика (B3): сводка по парку, приоритетный список, история по клику. */
export function FleetView({ openMechanic }: { openMechanic: (vehicleId: string) => void }) {
  const [data, setData] = useState<{ counts: Record<string, number>; vehicles: FleetRow[] } | null>(null);
  const [level, setLevel] = useState<string>("требует внимания+");
  const [selected, setSelected] = useState<string | null>(null);
  const [card, setCard] = useState<{ history: Check[]; trend: Trend; tickets: TicketRecord[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.fleet().then(setData).catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (!selected) return;
    setCard(null);
    api.vehicle(selected).then((r) => setCard({ history: r.history, trend: r.trend, tickets: r.tickets })).catch(() => undefined);
  }, [selected]);

  if (error) return <p className="flag injection">Сводка недоступна: {error}</p>;
  if (!data) return <p className="progress"><span className="spinner" />Загрузка сводки</p>;

  const rows = data.vehicles.filter((r) =>
    level === "все" ? true : level === "требует внимания+" ? r.level !== "норма" : r.level === level);
  const sel = data.vehicles.find((r) => r.vehicle_id === selected);

  return (
    <div className="fleet">
      <section className="summary">
        <h2>Состояние парка</h2>
        <p className="counts">
          {LEVELS.map((l) => (
            <button key={l} type="button" className={`count ${LEVEL_CLASS[l]}${level === l ? " on" : ""}`} onClick={() => setLevel(l)}>
              {l[0].toUpperCase() + l.slice(1)}: <strong>{data.counts[l] ?? 0}</strong>
            </button>
          ))}
          <button type="button" className={`count${level === "все" ? " on" : ""}`} onClick={() => setLevel("все")}>
            Все: <strong>{data.vehicles.length}</strong>
          </button>
        </p>
        <p className="hint">Порядок: карантин, затем требующие внимания по приоритету. Статус по последней проверке и динамике anomaly_score.</p>
      </section>
      <div className="fleet-grid">
        <table className="list">
          <thead>
            <tr><th>ТС</th><th>Статус</th><th>Причина</th><th className="r">score</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.vehicle_id} className={r.vehicle_id === selected ? "sel" : ""} onClick={() => setSelected(r.vehicle_id)}
                tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setSelected(r.vehicle_id)}>
                <td>
                  <span className="plate">{r.vehicle_id}</span>
                  <span className="sub">{r.garage_no} · {r.model || r.make} · {r.engine_model}</span>
                </td>
                <td><span className={`lvl ${LEVEL_CLASS[r.level]}`}>{r.level}</span><span className="sub">{date(r.checked_at)}</span></td>
                <td>{r.reason || STATUS_LABEL[r.status]}{r.trend === "рост" && r.level !== "норма" ? "; рост score" : ""}</td>
                <td className="r">{num(r.anomaly_score)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {sel && (
          <aside className="vcard">
            <h3>{sel.vehicle_id}</h3>
            <p className="sub">{sel.garage_no} · {sel.make} {sel.model ?? ""} · {sel.engine_model}</p>
            <p><span className={`lvl ${LEVEL_CLASS[sel.level]}`}>{sel.level}</span> {sel.reason}</p>
            {card && (
              <>
                <TrendChart checks={card.history} current={sel.last_session_id} />
                <p className="hint">Динамика anomaly_score: {card.trend.direction}.</p>
                <table className="hist">
                  <thead><tr><th>Дата</th><th>Проверка</th><th>Результат</th><th className="r">score</th></tr></thead>
                  <tbody>
                    {[...card.history].reverse().map((h) => (
                      <tr key={h.session_id}>
                        <td>{date(h.checked_at)}</td><td>{h.session_id}</td>
                        <td>{STATUS_LABEL[h.status]}{h.anomaly_title ? `: ${h.anomaly_title}` : ""}</td>
                        <td className="r">{num(h.anomaly_score)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {card.tickets.length > 0 && (
                  <p className="hint">Заявки: {card.tickets.map((t) => `${t.ticket_id} от ${date(t.created_at)}`).join(", ")}</p>
                )}
              </>
            )}
            <button type="button" className="primary wide" onClick={() => openMechanic(sel.vehicle_id)}>Открыть у механика</button>
          </aside>
        )}
      </div>
    </div>
  );
}
