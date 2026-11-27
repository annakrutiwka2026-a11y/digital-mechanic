import { useEffect, useMemo, useRef, useState } from "react";
import { api, chatStream, type AgentEvent } from "../api";
import type { AgentTurn, Check, Draft, Guard, Source, TicketRecord, Trend, Turn, Vehicle, Verdict, ViewerTarget } from "../types";
import { dateShort, plural, rub } from "../format";
import { AnswerView, GuardLine, SourcesLine } from "./AnswerView";
import { Plate } from "./Plate";
import { TicketForm } from "./TicketForm";
import { VerdictPanel } from "./VerdictPanel";

const TOOL_LABEL: Record<string, string> = {
  get_diagnosis: "ML-сервис: результат проверки",
  search_manual: "Поиск в руководстве",
  get_vehicle_history: "История ТС",
  prepare_ticket: "Черновик заявки",
  get_fleet_overview: "Сводка по парку",
};

const key = (v: string) => `dm.chat.v2.${v}`;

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
  const [picker, setPicker] = useState(false);
  const [tickets, setTickets] = useState<TicketRecord[]>([]);
  const bottom = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!vehicle) return;
    abort.current?.abort();
    setBusy(false);
    setSessionId(vehicle.last_session_id ?? "");
    try {
      const saved = localStorage.getItem(key(vehicle.vehicle_id));
      setTurns(saved ? (JSON.parse(saved) as Turn[]).filter((t) => !(t as AgentTurn).pending) : []);
    } catch {
      setTurns([]);
    }
    api.vehicle(vehicle.vehicle_id).then((r) => setTickets(r.tickets)).catch(() => setTickets([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vehicle?.vehicle_id]);

  useEffect(() => {
    if (vehicle) localStorage.setItem(key(vehicle.vehicle_id), JSON.stringify(turns.slice(-30)));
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

  async function send(message: string, shown?: string, action?: string) {
    if (!vehicle || busy || !message.trim()) return;
    const history = turns.slice(-10).map((t) => ({ role: t.role, content: t.text }));
    setTurns((prev) => [...prev, { role: "user", text: shown ?? message }, { role: "assistant", text: "", sources: [], trace: [], pending: true }]);
    setBusy(true);
    setInput("");
    const ctrl = new AbortController();
    abort.current = ctrl;
    if (action === "diagnose") {
      // вердикт строится без модели и показывается сразу; разбор агента приходит следом
      api.diagnosis(vehicle.vehicle_id, sessionId).then((d) => {
        if (!ctrl.signal.aborted)
          patchLast((t) => (t.verdict ? t : { ...t, verdict: d.verdict, trend: d.trend, history: d.history, tickets: d.tickets }));
      }).catch(() => undefined);
    }
    try {
      await chatStream(
        { vehicle_id: vehicle.vehicle_id, session_id: sessionId, message, history, mode: "mechanic", sources: knownSources, action },
        (e) => { if (!ctrl.signal.aborted) onEvent(e); },
        ctrl.signal,
      );
    } catch (err) {
      if (!ctrl.signal.aborted)
        patchLast((t) => ({ ...t, text: t.text || `Сервис недоступен: ${err instanceof Error ? err.message : String(err)}` }));
    } finally {
      if (!ctrl.signal.aborted) {
        setBusy(false);
        patchLast((t) => ({ ...t, pending: false }));
      }
    }
  }

  function onEvent(e: AgentEvent) {
    switch (e.type) {
      case "tool":
        patchLast((t) => ({ ...t, trace: [...t.trace, { kind: "tool", text: TOOL_LABEL[e.name as string] ?? String(e.name) }] }));
        break;
      case "search": {
        const pages = (e.pages as { pdf_page: number }[]).map((p) => p.pdf_page).join(", ");
        patchLast((t) => ({ ...t, trace: [...t.trace, { kind: "search", text: `«${e.query}» → с. ${pages}` }] }));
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
        for (const s of (e.sources as Source[]).slice(0, 4)) {
          const img = new Image();
          img.src = `/api/pages/${s.doc_id}/${s.pdf_page}.webp`;   // страница откроется без ожидания
        }
        break;
      case "usage":
        patchLast((t) => ({ ...t, usage: e.usage as AgentTurn["usage"], seconds: e.seconds as number }));
        break;
      case "error":
        patchLast((t) => ({ ...t, text: String(e.text) }));
        break;
    }
  }

  const open = (s: Source) => openViewer({ doc_id: s.doc_id, page: s.pdf_page, terms: s.terms, designation: s.designation });

  function onTicketDone(idx: number, r: { ticket_id: string; payload: unknown }) {
    setTurns((prev) => prev.map((t, i) => (i === idx ? { ...(t as AgentTurn), ticketResult: r } : t)));
    if (vehicle) api.vehicle(vehicle.vehicle_id).then((x) => setTickets(x.tickets)).catch(() => undefined);
  }

  function onTicketCancel(idx: number) {
    setTurns((prev) => prev.map((t, i) => (i === idx ? { ...(t as AgentTurn), draft: undefined } : t)));
  }

  if (!vehicle) return null;
  const checks = [...vehicle.sessions].reverse().slice(0, 5);

  return (
    <div className="mech">
      <section className="car">
        <button type="button" className="car-pick" onClick={() => setPicker(true)} aria-label="Выбрать транспортное средство">
          <Plate id={vehicle.vehicle_id} size="l" />
          <span className="car-meta">
            <span>{vehicle.model || vehicle.make}</span>
            <span className="car-engine">{vehicle.engine_model}</span>
          </span>
          <span className="chev" aria-hidden="true" />
        </button>
        <div className="checks" role="radiogroup" aria-label="Проверка">
          {checks.map((s) => (
            <button key={s.session_id} type="button" role="radio" aria-checked={s.session_id === sessionId}
              className={`check ${s.status}${s.session_id === sessionId ? " on" : ""}`} onClick={() => setSessionId(s.session_id)}>
              <span className="check-date">{dateShort(s.checked_at)}</span>
              <span className="check-id">{s.session_id}</span>
            </button>
          ))}
        </div>
        <button type="button" className="go" disabled={busy || !sessionId}
          onClick={() => void send(`Получить результат диагностики: проверка ${sessionId}`, `Результат проверки ${sessionId}`, "diagnose")}>
          Получить результат диагностики
        </button>
      </section>

      <section className="feed" aria-label="Диалог с агентом">
        {turns.map((t, i) =>
          t.role === "user" ? (
            <div key={i} className="q">{t.text}</div>
          ) : (
            <AgentMessage key={i} t={t as AgentTurn} open={open} tickets={tickets}
              onTicketDone={(r) => onTicketDone(i, r)} onTicketCancel={() => onTicketCancel(i)} />
          ),
        )}
        <div ref={bottom} />
      </section>

      <div className="dock">
        {lastVerdict && !busy && (
          <div className="dock-quick">
            {lastVerdict.status === "anomaly" && (
              <>
                <button type="button" onClick={() => void send("Создать заявку на дефектовку")}>Заявка</button>
                <button type="button" onClick={() => void send("Можно ли своим ходом перегнать машину на базу?")}>Перегон своим ходом</button>
                <button type="button" onClick={() => void send("Какие проверки и нормативы по руководству?")}>Нормативы</button>
              </>
            )}
            {lastVerdict.status === "check_failed" && (
              <button type="button" onClick={() => void send("Как правильно повторить запись?")}>Повторная запись</button>
            )}
          </div>
        )}
        <form onSubmit={(e) => { e.preventDefault(); void send(input); }}>
          <input aria-label="Вопрос агенту" value={input} onChange={(e) => setInput(e.target.value)} autoComplete="off"
            placeholder="Вопрос по двигателю" disabled={busy} enterKeyHint="send" />
          <button type="submit" className="send" disabled={busy || !input.trim()} aria-label="Отправить" />
        </form>
      </div>

      {picker && (
        <VehicleSheet vehicles={vehicles} current={vehicle.vehicle_id}
          onPick={(v) => { setVehicleId(v); setPicker(false); }} onClose={() => setPicker(false)} />
      )}
    </div>
  );
}

function AgentMessage({ t, open, tickets, onTicketDone, onTicketCancel }: {
  t: AgentTurn;
  open: (s: Source) => void;
  tickets: TicketRecord[];
  onTicketDone: (r: { ticket_id: string; payload: unknown }) => void;
  onTicketCancel: () => void;
}) {
  return (
    <article className="a">
      {t.verdict && <VerdictPanel v={t.verdict} history={t.history} trend={t.trend} tickets={tickets.length ? tickets : t.tickets} />}
      {t.notice && <div className="v-flag applicability">{t.notice}</div>}
      {t.pending && (
        <div className="working"><span className="dots" aria-hidden="true"><i /><i /><i /></span>
          {t.trace.length ? t.trace[t.trace.length - 1].text : "Агент работает"}</div>
      )}
      {t.text && <AnswerView text={t.text} sources={t.sources} open={open} />}
      {!t.pending && t.text && <SourcesLine sources={t.sources} open={open} />}
      {!t.pending && <GuardLine guard={t.guard} />}
      {t.draft && !t.ticketResult && <TicketForm draft={t.draft} onDone={onTicketDone} onCancel={onTicketCancel} />}
      {t.ticketResult && (
        <div className="done">
          <span className="done-id">{t.ticketResult.ticket_id}</span>
          <span>Заявка зарегистрирована в ТОиР</span>
          <details><summary>JSON</summary><pre>{JSON.stringify(t.ticketResult.payload, null, 2)}</pre></details>
        </div>
      )}
      {!t.pending && t.trace.length > 0 && (
        <details className="trace">
          <summary>
            {t.trace.length} {plural(t.trace.length, "шаг", "шага", "шагов")}
            {t.seconds ? ` · ${t.seconds.toFixed(1).replace(".", ",")} с` : ""}
            {t.usage ? ` · ${rub(t.usage.cost_rub)}` : ""}
          </summary>
          <ol>{t.trace.map((s, i) => <li key={i} className={s.kind}>{s.text}</li>)}</ol>
          {t.usage && <p>{t.usage.total_tokens.toLocaleString("ru-RU")} {plural(t.usage.total_tokens, "токен", "токена", "токенов")} · {t.usage.llm_calls} {plural(t.usage.llm_calls, "вызов", "вызова", "вызовов")} модели</p>}
        </details>
      )}
    </article>
  );
}

async function shrink(file: File): Promise<Blob> {
  // фото с телефона уменьшается до 1600 px по длинной стороне: быстрее отправка, номер читается так же
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k);
  c.height = Math.round(bmp.height * k);
  c.getContext("2d")!.drawImage(bmp, 0, 0, c.width, c.height);
  return new Promise((res) => c.toBlob((b) => res(b ?? file), "image/jpeg", 0.85));
}

function VehicleSheet({ vehicles, current, onPick, onClose }: {
  vehicles: Vehicle[]; current: string; onPick: (v: string) => void; onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const [ocr, setOcr] = useState<{ state: "busy" | "done" | "error"; text: string; match?: string } | null>(null);
  const norm = (s: string) => s.toLowerCase().replace(/[\s·-]/g, "");
  const list = vehicles.filter((v) => !q || norm(`${v.vehicle_id}${v.garage_no}${v.model}${v.make}${v.engine_model}`).includes(norm(q)));
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function onPhoto(file?: File) {
    if (!file) return;
    setOcr({ state: "busy", text: "Распознавание номера" });
    try {
      const r = await api.plate(await shrink(file));
      const m = r.matches[0];
      if (m) setOcr({ state: "done", text: m.exact ? "Номер распознан" : `Распознано ${m.recognized}, ближайший номер в парке`, match: m.vehicle_id });
      else setOcr({ state: "error", text: r.recognized.length ? `Номера ${r.recognized.join(", ")} нет в парке` : "Номер не распознан, снимите табличку ближе" });
    } catch (e) {
      setOcr({ state: "error", text: e instanceof Error ? e.message : String(e) });
    }
  }

  const matched = ocr?.match ? vehicles.find((v) => v.vehicle_id === ocr.match) : undefined;
  return (
    <div className="sheet-wrap" onClick={onClose}>
      <div className="sheet-panel" role="dialog" aria-modal="true" aria-label="Транспортные средства" onClick={(e) => e.stopPropagation()}>
        <div className="sheet-head">
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Номер, гаражный номер, модель" aria-label="Поиск ТС" />
          <label className="cam" aria-label="Фото госномера" title="Фото госномера">
            <input type="file" accept="image/*" capture="environment" onChange={(e) => void onPhoto(e.target.files?.[0])} />
            <span className="cam-ico" aria-hidden="true" />
          </label>
          <button type="button" className="x" onClick={onClose} aria-label="Закрыть" />
        </div>
        {ocr && (
          <div className={`ocr ${ocr.state}`}>
            {ocr.state === "busy" && <span className="dots" aria-hidden="true"><i /><i /><i /></span>}
            <span>{ocr.text}</span>
            {matched && (
              <button type="button" className="ocr-pick" onClick={() => onPick(matched.vehicle_id)}>
                <Plate id={matched.vehicle_id} size="s" />
                <span>{matched.model || matched.make} · {matched.engine_model}</span>
                <b>Выбрать</b>
              </button>
            )}
          </div>
        )}
        <ul className="vlist">
          {list.map((v) => (
            <li key={v.vehicle_id}>
              <button type="button" className={v.vehicle_id === current ? "on" : ""} onClick={() => onPick(v.vehicle_id)}>
                <Plate id={v.vehicle_id} size="s" />
                <span className="vl-model">{v.model || v.make}<em>{v.garage_no}</em></span>
                <span className="vl-engine">{v.engine_model}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
