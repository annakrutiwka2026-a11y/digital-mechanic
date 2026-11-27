import { useState } from "react";
import { api } from "../api";
import type { Draft } from "../types";

const URGENCY: [Draft["urgency"], string][] = [["high", "Высокий"], ["medium", "Средний"], ["low", "Низкий"]];

/** Черновик заявки на дефектовку. Механик правит любое поле и сам отправляет заявку в ТОиР (F7). */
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
  const unverifiedOps = draft.operations.filter((_, i) => !draft.checks.operations[i]);
  const unverifiedParts = draft.spare_parts.filter((_, i) => !draft.checks.spare_parts[i]);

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
      <h3>Заявка на дефектовку</h3>
      <p className="hint">{draft.vehicle_id} · проверка {draft.session_id} · тип {draft.anomaly_type}</p>
      {draft.duplicate_of.length > 0 && (
        <div className="flag applicability">По этому отклонению уже есть заявка: {draft.duplicate_of.join(", ")}.</div>
      )}
      <label htmlFor="t-c">Диагноз</label>
      <textarea id="t-c" rows={3} value={conclusion} onChange={(e) => setConclusion(e.target.value)} required />
      <label htmlFor="t-u">Приоритет</label>
      <select id="t-u" value={urgency} onChange={(e) => setUrgency(e.target.value as Draft["urgency"])}>
        {URGENCY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <label htmlFor="t-o">Работы <span className="hint">по одной в строке</span></label>
      <textarea id="t-o" rows={Math.max(3, draft.operations.length + 1)} value={ops} onChange={(e) => setOps(e.target.value)} required />
      {unverifiedOps.length > 0 && (
        <p className="warn-text">Нет на указанных страницах руководства: {unverifiedOps.map((x) => `«${x}»`).join(", ")}.</p>
      )}
      <label htmlFor="t-p">Запчасти <span className="hint">по одной в строке, можно оставить пустым</span></label>
      <textarea id="t-p" rows={Math.max(2, draft.spare_parts.length + 1)} value={parts} onChange={(e) => setParts(e.target.value)} />
      {unverifiedParts.length > 0 && (
        <p className="warn-text">Нет на указанных страницах руководства: {unverifiedParts.map((x) => `«${x}»`).join(", ")}.</p>
      )}
      <fieldset>
        <legend>Ссылки на руководство</legend>
        {refs.map((r, i) => (
          <div className="ref-row" key={i}>
            <span className="ref-doc">{r.manual}</span>
            <label className="inline">стр.
              <input type="number" min={1} value={r.pdf_page}
                onChange={(e) => setRefs(refs.map((x, j) => (j === i ? { ...x, pdf_page: Number(e.target.value) } : x)))} />
            </label>
            <button type="button" className="link" onClick={() => setRefs(refs.filter((_, j) => j !== i))}>Убрать</button>
          </div>
        ))}
      </fieldset>
      {error && <div className="flag injection">Заявка не отправлена: {error}</div>}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || refs.length === 0}>
          {busy ? "Отправка…" : "Отправить в ТОиР"}
        </button>
        <button type="button" onClick={onCancel} disabled={busy}>Отмена</button>
      </div>
    </form>
  );
}
