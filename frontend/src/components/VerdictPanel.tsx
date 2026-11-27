import type { Check, TicketRecord, Trend, Verdict } from "../types";
import { QUALITY_LABEL, URGENCY_LABEL, date, num } from "../format";
import { TrendChart } from "./TrendChart";

/** Вердикт по проверке: читается за несколько секунд, подробности по раскрытию. */
export function VerdictPanel({ v, history, trend, tickets }: {
  v: Verdict; history?: Check[]; trend?: Trend; tickets?: TicketRecord[];
}) {
  const tone = v.status === "normal" ? "ok" : v.status === "check_failed" ? "fail" : v.stop ? "bad" : "warn";
  return (
    <section className={`verdict ${tone}`} aria-live="polite">
      <div className="verdict-head">
        <div className="verdict-status">{v.headline}</div>
        {v.status === "anomaly" && <div className="verdict-type">{v.anomaly_title} <span className="code">{v.anomaly_type}</span></div>}
      </div>
      <p className="verdict-release">{v.release}</p>
      <dl className="facts">
        {v.status === "anomaly" && (
          <>
            <dt>Риск</dt><dd>{v.risk}</dd>
            <dt>Приоритет заявки</dt><dd>{URGENCY_LABEL[v.urgency ?? "medium"]}</dd>
          </>
        )}
        {v.status !== "check_failed" && (
          <>
            <dt>anomaly_score</dt><dd>{num(v.anomaly_score)}</dd>
            <dt>Уверенность</dt><dd>{num(v.confidence)}</dd>
          </>
        )}
        <dt>Запись</dt><dd>{QUALITY_LABEL[v.signal_quality] ?? v.signal_quality}</dd>
        <dt>Надёжность</dt><dd>{v.reliability}</dd>
      </dl>
      {v.flags.map((f, i) => (
        <div key={i} className={`flag ${f.kind}`}>
          {f.text}
          {f.dropped && f.dropped.length > 0 && (
            <details><summary>Текст инструкции</summary><p className="dropped">{f.dropped.join(" ")}</p></details>
          )}
        </div>
      ))}
      {v.retry_steps && (
        <ol className="steps">{v.retry_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      )}
      {history && history.length > 1 && (
        <details className="dyn" open={trend?.direction === "рост" || trend?.direction === "снижение после отклонения"}>
          <summary>
            Динамика anomaly_score: {trend?.direction}{trend?.series ? ` (${trend.series})` : ""}
          </summary>
          <TrendChart checks={history} current={v.session_id} />
        </details>
      )}
      {tickets && tickets.length > 0 && (
        <div className="prev-tickets">
          Заявки по ТС: {tickets.map((t) => `${t.ticket_id} (${t.anomaly_type}, ${date(t.created_at)})`).join("; ")}
        </div>
      )}
      <details>
        <summary>Данные ML-сервиса</summary>
        <dl className="facts small">
          <dt>Проверка</dt><dd>{v.session_id}</dd>
          <dt>Описание признаков</dt><dd>{v.description || "—"}</dd>
          <dt>Версия модели</dt><dd>{v.model_version}</dd>
          <dt>Двигатель</dt><dd>{v.engine_model}</dd>
        </dl>
      </details>
    </section>
  );
}
