import { useState } from "react";
import { api } from "../api";
import type { Draft } from "../types";
import { docTag } from "./AnswerView";

const URGENCY: [Draft["urgency"], string][] = [["high", "Высокий"], ["medium", "Средний"], ["low", "Низкий"]];

/** Черновик заявки на дефектовку: всё редактируется, отправка в ТОиР — только кнопкой механика (F7). */
export function TicketForm({ draft, onDone, onCancel }: {
  draft: Draft;
  onDone: (r: { ticket_id: string; payload: unknown }) => void;
  onCancel: () => void;
}) {
  const [conclusion, setConclusion] = useState(draft.conclusion);
  const [urgency, setUrgency] = useState<Draft["urgency"]>(draft.urgency);
  const [ops, setOps] = useState(draft.operations.join("\n"));
  const [parts, setParts] = useState(draft.spare_parts.join("\n"));
  const [refs, setRefs] = useState(draft.references.map((r) => ({ ...r })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
  const unverified = [
    ...draft.operations.filter((_, i) => !draft.checks.operations[i]),
    ...draft.spare_parts.filter((_, i) => !draft.checks.spare_parts[i]),
  ];

  async function submit() {
    setBusy(true);
    setError("");
    try {
      const r = await api.submitTicket({
        vehicle_id: draft.vehicle_id, session_id: draft.session_id, anomaly_type: draft.anomaly_type,
        conclusion: conclusion.trim(), urgency, operations: lines(ops), spare_parts: lines(parts),
        references: refs.filter((r) => r.manual && r.pdf_page >= 1),
      });
      onDone(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="ticket" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <div className="ticket-head">
        <span>Заявка на дефектовку</span>
        <span className="ticket-code">{draft.anomaly_type} · {draft.session_id}</span>
      </div>
      {draft.duplicate_of.length > 0 && <div className="v-flag applicability">Уже есть заявка {draft.duplicate_of.join(", ")}</div>}
      <label htmlFor="t-c">Диагноз</label>
      <textarea id="t-c" rows={2} value={conclusion} onChange={(e) => setConclusion(e.target.value)} required />
      <div className="seg seg-light" role="radiogroup" aria-label="Приоритет">
        {URGENCY.map(([v, l]) => (
          <button key={v} type="button" role="radio" aria-checked={urgency === v} className={`${v}${urgency === v ? " on" : ""}`}
            onClick={() => setUrgency(v)}>{l}</button>
        ))}
      </div>
      <label htmlFor="t-o">Работы</label>
      <textarea id="t-o" rows={Math.max(3, draft.operations.length + 1)} value={ops} onChange={(e) => setOps(e.target.value)} required />
      <label htmlFor="t-p">Запчасти</label>
      <textarea id="t-p" rows={Math.max(2, draft.spare_parts.length + 1)} value={parts} onChange={(e) => setParts(e.target.value)} placeholder="—" />
      {unverified.length > 0 && <p className="ticket-warn">Нет на страницах руководства: {unverified.map((x) => `«${x}»`).join(", ")}</p>}
      <div className="ticket-refs">
        {refs.map((r, i) => (
          <span className="tref" key={i}>
            {docTag(r.manual) || "Руководство"}&nbsp;с.
            <input type="number" min={1} value={r.pdf_page} aria-label="Страница"
              onChange={(e) => setRefs(refs.map((x, j) => (j === i ? { ...x, pdf_page: Number(e.target.value) } : x)))} />
            <button type="button" className="x small" onClick={() => setRefs(refs.filter((_, j) => j !== i))} aria-label="Убрать ссылку" />
          </span>
        ))}
      </div>
      {error && <div className="v-flag injection">{error}</div>}
      <div className="ticket-actions">
        <button type="submit" className="go" disabled={busy || refs.length === 0}>{busy ? "Отправка…" : "Отправить в ТОиР"}</button>
        <button type="button" className="ghost" onClick={onCancel} disabled={busy}>Отмена</button>
      </div>
    </form>
  );
}
