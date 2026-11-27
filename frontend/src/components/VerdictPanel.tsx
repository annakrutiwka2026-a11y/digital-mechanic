import type { Check, TicketRecord, Trend, Verdict } from "../types";
import { QUALITY_LABEL, URGENCY_LABEL, date, num } from "../format";
import { TrendChart } from "./TrendChart";

/** Вердикт: статус, решение о выпуске и три показателя ML. Подробности — по раскрытию. */
export function VerdictPanel({ v, history, trend, tickets }: {
  v: Verdict; history?: Check[]; trend?: Trend; tickets?: TicketRecord[];
}) {
  const tone = v.status === "normal" ? "ok" : v.status === "check_failed" ? "fail" : v.stop ? "bad" : "warn";
  const score = v.anomaly_score ?? 0;
  return (
    <section className={`verdict ${tone}`} aria-live="polite">
      <div className="v-status">{v.headline}</div>
      {v.status === "anomaly" && <div className="v-title">{v.anomaly_title}</div>}
      <div className="v-decision">{v.release}</div>
      {v.status !== "check_failed" && (
        <div className="v-metrics">
          <div className="v-bar" aria-hidden="true"><span style={{ width: `${Math.round(score * 100)}%` }} /><i /></div>
          <span>оценка отклонения <b>{num(v.anomaly_score)}</b></span>
          <span>уверенность модели <b>{num(v.confidence)}</b></span>
          <span>{QUALITY_LABEL[v.signal_quality] ?? v.signal_quality}</span>
          {v.status === "anomaly" && <span>приоритет <b>{URGENCY_LABEL[v.urgency ?? "medium"]}</b></span>}
        </div>
      )}
      {v.flags.map((f, i) => (
        <div key={i} className={`v-flag ${f.kind}`}>
          {f.text}
          {f.dropped && f.dropped.length > 0 && <q>{f.dropped.join(" ")}</q>}
        </div>
      ))}
      {v.retry_steps && (
        <ol className="v-steps">{v.retry_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      )}
      {history && history.length > 1 && trend && (
        <div className="v-trend">
          <div className="v-trend-head">
            <span>Динамика</span>
            <b>{trend.direction}</b>
          </div>
          <TrendChart checks={history} current={v.session_id} />
        </div>
      )}
      {tickets && tickets.length > 0 && (
        <div className="v-tickets">
          {tickets.map((t) => <span key={t.ticket_id}>{t.ticket_id} · {t.anomaly_type} · {date(t.created_at)}</span>)}
        </div>
      )}
      <details className="v-raw">
        <summary>Данные ML</summary>
        <dl>
          <dt>Признаки</dt><dd>{v.description || "—"}</dd>
          <dt>Тип</dt><dd>{v.anomaly_type ?? "—"}</dd>
          <dt>anomaly_score</dt><dd>{num(v.anomaly_score)}</dd>
          <dt>Проверка</dt><dd>{v.session_id}</dd>
          <dt>Модель</dt><dd>{v.model_version}</dd>
          <dt>Надёжность</dt><dd>{v.reliability}</dd>
        </dl>
      </details>
    </section>
  );
}
