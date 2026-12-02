import type { ReactNode } from "react";

/** A 12-point trend line in the de-emphasis colour, current period in the accent. */
export function Sparkline({ values, label }: { values: (number | null)[]; label: string }) {
  const pts = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (pts.length < 2) return null;
  const W = 96;
  const H = 28;
  const lo = Math.min(...pts.map((p) => p[1]));
  const hi = Math.max(...pts.map((p) => p[1]));
  const x = (i: number) => 2 + (i / (values.length - 1)) * (W - 6);
  const y = (v: number) => H - 3 - ((v - lo) / (hi - lo || 1)) * (H - 6);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const last = pts[pts.length - 1];
  return (
    <svg width={W} height={H} className="fin-spark" role="img" aria-label={label}>
      <path d={d} fill="none" style={{ stroke: "var(--fin-muted-mark)" }} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(last[0])} cy={y(last[1])} r={3} style={{ fill: "var(--fin-accent)", stroke: "var(--fin-surface)" }} strokeWidth={1.5} />
    </svg>
  );
}

/** Stat tile: label, value, an optional signed delta vs a named period, an optional sparkline.
 *  `good` says whether the delta's direction is good news (spending up = bad, income up = good). */
export function StatTile({
  label,
  value,
  delta,
  deltaLabel,
  good,
  trend,
  note,
}: {
  label: string;
  value: ReactNode;
  delta?: number | null;
  deltaLabel?: string;
  good?: boolean;
  trend?: (number | null)[];
  note?: ReactNode;
}) {
  // `good` = up is good news; the tone follows the direction actually taken
  const tone = delta == null || delta === 0 || good == null ? "" : (delta > 0) === good ? "good" : "bad";
  return (
    <div className="fin-card fin-stat">
      <div className="fin-stat-label">{label}</div>
      <div className="fin-stat-row">
        <div className="fin-stat-value">{value}</div>
        {trend && <Sparkline values={trend} label={`${label}, last ${trend.length} months`} />}
      </div>
      {delta != null && Number.isFinite(delta) && (
        <div className={`fin-delta ${tone}`}>
          <span aria-hidden>{delta > 0 ? "▲" : delta < 0 ? "▼" : "•"}</span> {Math.abs(delta).toFixed(0)}% {deltaLabel}
        </div>
      )}
      {note && <div className="fin-stat-note">{note}</div>}
    </div>
  );
}
