import type { Check } from "../types";
import { dateShort, num } from "../format";

/** anomaly_score по последним проверкам (B2). Сбой записи показан пустым кружком на оси. */
export function TrendChart({ checks, current }: { checks: Check[]; current?: string | null }) {
  const pts = checks.slice(-5);
  if (pts.length < 2) return null;
  const W = 340, H = 132, L = 30, R = 28, T = 14, B = 30;
  const x = (i: number) => L + (i * (W - L - R)) / Math.max(1, pts.length - 1);
  const y = (v: number) => T + (1 - v) * (H - T - B);
  const scored = pts.map((c, i) => ({ c, i })).filter((p) => p.c.anomaly_score != null);
  const path = scored.map((p, k) => `${k ? "L" : "M"}${x(p.i).toFixed(1)},${y(p.c.anomaly_score as number).toFixed(1)}`).join(" ");
  return (
    <svg className="trend" viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label="anomaly_score по последним проверкам">
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className={v === 0.5 ? "grid mid" : "grid"} />
          <text x={L - 6} y={y(v) + 3.5} textAnchor="end" className="ax">{num(v, 1)}</text>
        </g>
      ))}
      <path d={path} className="line" />
      {pts.map((c, i) => {
        const cur = c.session_id === current;
        if (c.anomaly_score == null) {
          return (
            <g key={c.session_id}>
              <circle cx={x(i)} cy={y(0)} r={4} className="pt failed" />
              <text x={x(i)} y={H - 16} textAnchor="middle" className="ax">{dateShort(c.checked_at)}</text>
              <text x={x(i)} y={H - 4} textAnchor="middle" className={cur ? "ax cur" : "ax"}>сбой</text>
            </g>
          );
        }
        return (
          <g key={c.session_id}>
            <circle cx={x(i)} cy={y(c.anomaly_score)} r={cur ? 5 : 3.6}
              className={`pt ${c.status === "anomaly" ? "bad" : "ok"}${cur ? " cur" : ""}`} />
            <text x={x(i)} y={y(c.anomaly_score) - 8} textAnchor="middle" className="val">{num(c.anomaly_score)}</text>
            <text x={x(i)} y={H - 16} textAnchor="middle" className="ax">{dateShort(c.checked_at)}</text>
            <text x={x(i)} y={H - 4} textAnchor="middle" className={cur ? "ax cur" : "ax"}>{c.session_id}</text>
          </g>
        );
      })}
    </svg>
  );
}
