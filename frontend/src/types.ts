export type Status = "normal" | "anomaly" | "check_failed";

export interface SessionShort {
  session_id: string;
  checked_at?: string | null;
  status: Status;
}

export interface Vehicle {
  vehicle_id: string;
  garage_no?: string | null;
  make?: string | null;
  model?: string | null;
  vehicle_type?: string | null;
  engine_model: string;
  fuel?: string | null;
  sessions: SessionShort[];
  last_session_id?: string | null;
}

export interface Check {
  session_id: string;
  checked_at?: string | null;
  status: Status;
  anomaly_type?: string | null;
  anomaly_title?: string | null;
  anomaly_score?: number | null;
  confidence?: number | null;
  signal_quality?: string | null;
  description?: string;
}

export interface Trend {
  points: [string, string | null, number][];
  direction: string;
  delta: number | null;
  series?: string;
}

export interface TicketRecord {
  ticket_id: string;
  vehicle_id: string;
  session_id: string;
  anomaly_type: string;
  urgency: string;
  created_at: string;
  conclusion?: string;
}

export interface Flag {
  kind: "injection" | "applicability" | string;
  text: string;
  dropped?: string[];
}

export interface Verdict {
  status: Status;
  vehicle_id: string;
  session_id: string;
  engine_model: string;
  headline: string;
  summary: string;
  release: string;
  risk: string | null;
  urgency: "low" | "medium" | "high" | null;
  reliability: string;
  anomaly_type: string | null;
  anomaly_title: string | null;
  anomaly_score: number | null;
  confidence: number | null;
  signal_quality: string;
  model_version: string;
  description: string;
  flags: Flag[];
  ticket_allowed: boolean;
  stop?: boolean;
  retry_steps?: string[];
}

export interface Source {
  n: number;
  doc_id: string;
  designation: string;
  title: string;
  pdf_page: number;
  terms: string[];
  excerpt: string;
}

export interface Guard {
  numbers_checked: number;
  numbers_verified: number;
  removed: { text: string; numbers: string[] }[];
  corrected: string[];
  engine_model: string;
  documents: string[];
}

export interface Reference {
  manual: string;
  pdf_page: number;
}

export interface Draft {
  vehicle_id: string;
  session_id: string;
  anomaly_type: string;
  conclusion: string;
  urgency: "low" | "medium" | "high";
  operations: string[];
  spare_parts: string[];
  references: Reference[];
  checks: { operations: boolean[]; spare_parts: boolean[] };
  source_ids: number[];
  duplicate_of: string[];
}

export interface TraceStep {
  kind: "tool" | "search" | "error" | "notice";
  text: string;
}

export interface AgentTurn {
  role: "assistant";
  text: string;
  sources: Source[];
  guard?: Guard;
  verdict?: Verdict;
  trend?: Trend;
  history?: Check[];
  tickets?: TicketRecord[];
  draft?: Draft;
  trace: TraceStep[];
  usage?: { total_tokens: number; cost_rub: number; llm_calls: number };
  seconds?: number;
  pending?: boolean;
  notice?: string;
  ticketResult?: { ticket_id: string; payload: unknown };
}

export interface UserTurn {
  role: "user";
  text: string;
}

export type Turn = AgentTurn | UserTurn;

export interface FleetRow {
  vehicle_id: string;
  garage_no?: string;
  make?: string;
  model?: string | null;
  engine_model: string;
  last_session_id: string;
  checked_at?: string;
  status: Status;
  anomaly_type?: string | null;
  anomaly_title?: string | null;
  anomaly_score?: number | null;
  confidence?: number | null;
  level: "норма" | "требует внимания" | "карантин";
  reason: string;
  priority: number;
  trend: string;
  tickets: number;
}

export interface ViewerTarget {
  doc_id: string;
  page: number;
  terms: string[];
  designation: string;
}

export interface JournalEntry {
  at: string;
  vehicle_id: string;
  session_id: string | null;
  kind: string;
  message: string;
  tools: string[];
  sources: string[];
  numbers_checked: number;
  numbers_verified: number;
  removed: number;
  tokens: number;
  cost_rub: number;
  seconds: number;
  ticket_id: string | null;
}
