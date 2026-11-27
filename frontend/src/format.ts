import type { Status } from "./types";

export const STATUS_LABEL: Record<Status, string> = {
  normal: "Норма",
  anomaly: "Отклонение",
  check_failed: "Сбой проверки",
};

export const URGENCY_LABEL: Record<string, string> = { low: "низкий", medium: "средний", high: "высокий" };

export const QUALITY_LABEL: Record<string, string> = {
  good: "запись чистая",
  warning: "запись с помехами",
  bad: "запись непригодна",
};

export function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return "—";
  return v.toFixed(digits).replace(".", ",");
}

export function date(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric" });
}

export function dateShort(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" });
}

export function rub(v: number): string {
  return v.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " ₽";
}

export function vehicleTitle(v: { garage_no?: string | null; make?: string | null; model?: string | null }): string {
  return [v.garage_no, v.model || v.make].filter(Boolean).join(" · ");
}

export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  if (b === 1) return one;
  return many;
}
