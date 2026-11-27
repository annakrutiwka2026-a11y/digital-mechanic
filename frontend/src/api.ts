import type { Check, Draft, FleetRow, JournalEntry, TicketRecord, Trend, Vehicle } from "./types";

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let detail = `${r.status}`;
    try {
      const body = await r.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* тело без JSON */
    }
    throw new Error(detail);
  }
  return r.json() as Promise<T>;
}

export const api = {
  vehicles: () => fetch("/api/vehicles").then((r) => json<{ synthetic: boolean; vehicles: Vehicle[] }>(r)),
  vehicle: (id: string) =>
    fetch(`/api/vehicles/${encodeURIComponent(id)}`).then((r) =>
      json<{ vehicle: Vehicle; history: Check[]; trend: Trend; tickets: TicketRecord[];
        manuals: { doc_id: string; designation: string; title: string; pages: number }[] }>(r),
    ),
  fleet: () => fetch("/api/fleet").then((r) => json<{ counts: Record<string, number>; vehicles: FleetRow[] }>(r)),
  page: (doc: string, page: number, terms: string[]) =>
    fetch(`/api/pages/${doc}/${page}?terms=${encodeURIComponent(terms.join("|"))}`).then((r) =>
      json<{ designation: string; title: string; pdf_page: number; pages: number; boxes: number[][]; text: string }>(r),
    ),
  diagnosis: (vid: string, sid: string) =>
    fetch(`/api/diagnosis/${encodeURIComponent(vid)}/${encodeURIComponent(sid)}`).then((r) =>
      json<{ verdict: import("./types").Verdict; trend: Trend; history: Check[]; tickets: TicketRecord[] }>(r),
    ),
  plate: (image: Blob) =>
    fetch("/api/plate", { method: "POST", headers: { "Content-Type": image.type || "image/jpeg" }, body: image })
      .then((r) => json<{ recognized: string[]; matches: { vehicle_id: string; recognized: string; exact: boolean; model?: string; engine_model?: string }[] }>(r)),
  journal: () => fetch("/api/journal?limit=30").then((r) => json<{ entries: JournalEntry[] }>(r)),
  submitTicket: (t: Omit<Draft, "checks" | "source_ids" | "duplicate_of">) =>
    fetch("/api/tickets", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(t) })
      .then((r) => json<{ ticket_id: string; status: string; payload: unknown }>(r)),
};

export type AgentEvent = { type: string; [k: string]: unknown };

/** Поток событий агента (SSE поверх POST). Если прокси копит ответ, события придут разом в конце. */
export async function chatStream(body: unknown, onEvent: (e: AgentEvent) => void, signal?: AbortSignal) {
  const r = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) {
    let detail = `${r.status}`;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* без тела */
    }
    throw new Error(detail);
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) {
        if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)));
      }
    }
  }
}
