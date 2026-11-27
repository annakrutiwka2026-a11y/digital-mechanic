import { useEffect, useMemo, useRef, useState } from "react";
import { api, chatStream, type AgentEvent } from "../api";
import type { AgentTurn, Check, Draft, Guard, Source, TicketRecord, Trend, Turn, Vehicle, Verdict, ViewerTarget } from "../types";
import { STATUS_LABEL, date, plural, rub, vehicleTitle } from "../format";
import { AnswerView, GuardLine, SourcesList } from "./AnswerView";
import { TicketForm } from "./TicketForm";
import { VerdictPanel } from "./VerdictPanel";

const TOOL_LABEL: Record<string, string> = {
  get_diagnosis: "Запрос результата в ML-сервис",
  search_manual: "Поиск в руководстве",
  get_vehicle_history: "История проверок ТС",
  prepare_ticket: "Черновик заявки",
  get_fleet_overview: "Сводка по парку",
};

function storageKey(v: string) {
  return `dm.chat.v1.${v}`;
}

export function MechanicView({ vehicles, vehicleId, setVehicleId, openViewer }: {
  vehicles: Vehicle[];
  vehicleId: string;
  setVehicleId: (v: string) => void;
  openViewer: (t: ViewerTarget) => void;
}) {
  const vehicle = vehicles.find((v) => v.vehicle_id === vehicleId) ?? vehicles[0];
  const [sessionId, setSessionId] = useState<string>(vehicle?.last_session_id ?? "");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [input, setInput] = useState("");
  const [card, setCard] = useState<{ history: Check[]; trend: Trend; tickets: TicketRecord[] } | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!vehicle) return;
    setSessionId(vehicle.last_session_id ?? "");
    try {
      const saved = localStorage.getItem(storageKey(vehicle.vehicle_id));
      setTurns(saved ? (JSON.parse(saved) as Turn[]).filter((t) => !(t as AgentTurn).pending) : []);
    } catch {
      setTurns([]);
    }
    api.vehicle(vehicle.vehicle_id).then((r) => setCard({ history: r.history, trend: r.trend, tickets: r.tickets })).catch(() => setCard(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vehicle?.vehicle_id]);

  useEffect(() => {
    if (vehicle) localStorage.setItem(storageKey(vehicle.vehicle_id), JSON.stringify(turns.slice(-30)));
  }, [turns, vehicle]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length]);

  const lastVerdict = useMemo(() => {
    for (let i = turns.length - 1; i >= 0; i--) {
      const t = turns[i] as AgentTurn;
      if (t.role === "assistant" && t.verdict) return t.verdict;
    }
    return null;
  }, [turns]);

  const knownSources = useMemo(() => {
    const seen = new Map<string, { doc_id: string; pdf_page: number }>();
    for (const t of turns) {
      if (t.role === "assistant") for (const s of (t as AgentTurn).sources) seen.set(`${s.doc_id}:${s.pdf_page}`, { doc_id: s.doc_id, pdf_page: s.pdf_page });
    }
    return [...seen.values()].slice(-8);
  }, [turns]);

  function patchLast(fn: (t: AgentTurn) => AgentTurn) {
    setTurns((prev) => {
      const copy = [...prev];
      const i = copy.length - 1;
      if (i >= 0 && copy[i].role === "assistant") copy[i] = fn(copy[i] as AgentTurn);
      return copy;
    });
  }

  async function send(message: string) {
    if (!vehicle || busy || !message.trim()) return;
    const history = turns.slice(-10).map((t) => ({ role: t.role, content: t.text }));
    setTurns((prev) => [...prev, { role: "user", text: message }, { role: "assistant", text: "", sources: [], trace: [], pending: true }]);
    setBusy(true);
    setInput("");
    abort.current = new AbortController();
    try {
      await chatStream(
        { vehicle_id: vehicle.vehicle_id, session_id: sessionId, message, history, mode: "mechanic", sources: knownSources },
        (e: AgentEvent) => onEvent(e),
        abort.current.signal,
      );
    } catch (err) {
      patchLast((t) => ({ ...t, pending: false, text: t.text || `Ошибка: ${err instanceof Error ? err.message : String(err)}` }));
    } finally {
      setBusy(false);
      patchLast((t) => ({ ...t, pending: false }));
    }
  }

  function onEvent(e: AgentEvent) {
    switch (e.type) {
      case "tool":
        patchLast((t) => ({ ...t, trace: [...t.trace, { kind: "tool", text: TOOL_LABEL[e.name as string] ?? String(e.name) }] }));
        break;
      case "search": {
        const pages = (e.pages as { document: string; pdf_page: number }[]).map((p) => `стр. ${p.pdf_page}`).join(", ");
        patchLast((t) => ({ ...t, trace: [...t.trace, { kind: "search", text: `«${e.query}»: ${pages}` }] }));
        break;
      }
      case "verdict":
        patchLast((t) => ({ ...t, verdict: e.verdict as Verdict, trend: e.trend as Trend, history: e.history as Check[], tickets: e.tickets as TicketRecord[] }));
        break;
      case "history":
        patchLast((t) => ({ ...t, history: e.history as Check[], trend: e.trend as Trend, tickets: e.tickets as TicketRecord[] }));
        break;
      case "ticket_draft":
        patchLast((t) => ({ ...t, draft: e.draft as Draft }));
        break;
      case "tool_error":
        patchLast((t) => ({ ...t, trace: [...t.trace, { kind: "error", text: String(e.text) }] }));
        break;
      case "notice":
        patchLast((t) => ({ ...t, notice: String(e.text) }));
        break;
      case "answer":
        patchLast((t) => ({ ...t, text: String(e.text), sources: e.sources as Source[], guard: e.guard as Guard }));
        break;
      case "usage":
        patchLast((t) => ({ ...t, usage: e.usage as AgentTurn["usage"], seconds: e.seconds as number }));
        break;
      case "error":
        patchLast((t) => ({ ...t, text: `Ошибка: ${String(e.text)}` }));
        break;
    }
  }

  function open(s: Source) {
    openViewer({ doc_id: s.doc_id, page: s.pdf_page, terms: s.terms, designation: s.designation });
  }

  function onTicketDone(idx: number, r: { ticket_id: string; payload: unknown }) {
    setTurns((prev) => prev.map((t, i) => (i === idx ? { ...(t as AgentTurn), ticketResult: r } : t)));
    if (vehicle) api.vehicle(vehicle.vehicle_id).then((x) => setCard({ history: x.history, trend: x.trend, tickets: x.tickets })).catch(() => undefined);
  }

  function onTicketCancel(idx: number) {
    setTurns((prev) => prev.map((t, i) => (i === idx ? { ...(t as AgentTurn), draft: undefined, text: (t as AgentTurn).text + "\nЗаявка не отправлена." } : t)));
  }

  if (!vehicle) return null;
  const session = vehicle.sessions.find((s) => s.session_id === sessionId);
  const groups = [...new Set(vehicles.map((v) => v.engine_model))];

  return (
    <div className="mechanic">
      <section className="pick">
        <div className="field">
          <label htmlFor="veh">Транспортное средство</label>
          <select id="veh" value={vehicle.vehicle_id} onChange={(e) => setVehicleId(e.target.value)}>
            {groups.map((g) => (
              <optgroup key={g} label={g}>
                {vehicles.filter((v) => v.engine_model === g).map((v) => (
                  <option key={v.vehicle_id} value={v.vehicle_id}>{v.vehicle_id} · {vehicleTitle(v)}</option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="ses">Проверка</label>
          <select id="ses" value={sessionId} onChange={(e) => setSessionId(e.target.value)}>
            {[...vehicle.sessions].reverse().map((s) => (
              <option key={s.session_id} value={s.session_id}>{s.session_id} · {date(s.checked_at)}</option>
            ))}
          </select>
        </div>
        <p className="vehicle-line">
          {vehicle.make}{vehicle.model ? ` ${vehicle.model}` : ""} · двигатель <strong>{vehicle.engine_model}</strong>
          {session ? ` · проверка от ${date(session.checked_at)}` : ""}
        </p>
        <button type="button" className="primary wide" disabled={busy || !sessionId}
          onClick={() => void send(`Получить результат диагностики: проверка ${sessionId}`)}>
          Получить результат диагностики
        </button>
      </section>

      <section className="chat" aria-label="Диалог с агентом">
        {turns.length === 0 && (
          <p className="empty">Результат проверки и ответы по руководству {vehicle.engine_model} появятся здесь.</p>
        )}
        {turns.map((t, i) =>
          t.role === "user" ? (
            <div key={i} className="msg user"><p>{t.text}</p></div>
          ) : (
            <AgentMessage key={i} t={t as AgentTurn} open={open}
              onTicketDone={(r) => onTicketDone(i, r)} onTicketCancel={() => onTicketCancel(i)}
              card={card} />
          ),
        )}
        <div ref={bottom} />
      </section>

      <div className="composer">
        {lastVerdict && !busy && (
          <div className="quick">
            {lastVerdict.status === "anomaly" && (
              <>
                <button type="button" onClick={() => void send("Создать заявку на дефектовку")}>Заявка на дефектовку</button>
                <button type="button" onClick={() => void send("Можно ли своим ходом перегнать машину на базу?")}>Перегон своим ходом</button>
                <button type="button" onClick={() => void send("Какой порядок проверки и какие нормативы по руководству?")}>Порядок проверки</button>
              </>
            )}
            {lastVerdict.status === "check_failed" && (
              <button type="button" onClick={() => void send("Как правильно повторить запись?")}>Повторная запись</button>
            )}
            {lastVerdict.status === "normal" && (
              <button type="button" onClick={() => void send("Покажи историю проверок этого ТС")}>История проверок</button>
            )}
          </div>
        )}
        <form onSubmit={(e) => { e.preventDefault(); void send(input); }}>
          <label htmlFor="q" className="sr">Вопрос агенту</label>
          <input id="q" value={input} onChange={(e) => setInput(e.target.value)} autoComplete="off"
            placeholder={`Вопрос по ${vehicle.engine_model}`} disabled={busy} />
          <button type="submit" className="primary" disabled={busy || !input.trim()}>Отправить</button>
        </form>
      </div>
    </div>
  );
}

function AgentMessage({ t, open, onTicketDone, onTicketCancel, card }: {
  t: AgentTurn;
  open: (s: Source) => void;
  onTicketDone: (r: { ticket_id: string; payload: unknown }) => void;
  onTicketCancel: () => void;
  card: { history: Check[]; trend: Trend; tickets: TicketRecord[] } | null;
}) {
  return (
    <div className="msg agent">
      {t.verdict && <VerdictPanel v={t.verdict} history={t.history} trend={t.trend} tickets={card?.tickets ?? t.tickets} />}
      {t.notice && <div className="flag applicability">{t.notice}</div>}
      {t.pending && (
        <div className="progress">
          <span className="spinner" aria-hidden="true" />
          {t.trace.length ? t.trace[t.trace.length - 1].text : "Агент обрабатывает запрос"}
        </div>
      )}
      {t.text && <AnswerView text={t.text} sources={t.sources} open={open} />}
      {!t.pending && t.text && (
        <>
          <SourcesList sources={t.sources} open={open} />
          <GuardLine guard={t.guard} />
        </>
      )}
      {t.draft && !t.ticketResult && <TicketForm draft={t.draft} onDone={onTicketDone} onCancel={onTicketCancel} />}
      {t.ticketResult && (
        <div className="ticket-ok">
          Заявка <strong>{t.ticketResult.ticket_id}</strong> зарегистрирована в ТОиР.
          <details><summary>Переданные данные</summary><pre>{JSON.stringify(t.ticketResult.payload, null, 2)}</pre></details>
        </div>
      )}
      {!t.pending && t.trace.length > 0 && (
        <details className="trace">
          <summary>
            Ход работы агента: {t.trace.length} {plural(t.trace.length, "шаг", "шага", "шагов")}
            {t.seconds ? ` · ${t.seconds.toFixed(1).replace(".", ",")} с` : ""}
            {t.usage ? ` · ${t.usage.total_tokens.toLocaleString("ru-RU")} ${plural(t.usage.total_tokens, "токен", "токена", "токенов")} · ${rub(t.usage.cost_rub)}` : ""}
          </summary>
          <ol>{t.trace.map((s, i) => <li key={i} className={s.kind}>{s.text}</li>)}</ol>
        </details>
      )}
    </div>
  );
}

export { STATUS_LABEL };
