import { useState, type ReactNode } from "react";
import { useWidth } from "./hooks";
import { barPath, compact, textWidth, type Unit } from "./scale";

export interface BarRow {
  key: string;
  label: string;
  value: number;
  color: string;
  /** Extra text after the value (e.g. "↑ 12% vs previous"). Text colour only. */
  note?: ReactNode;
  /** A thin tick on the bar (e.g. this category's budget for the period). */
  mark?: number | null;
  markLabel?: string;
}

/** Ranked horizontal bars on one baseline, largest first: the form for comparing parts of a
 *  whole. Name on the left, value at the bar's tip, an optional tick (budget). Clickable rows. */
export function RankedBars({
  rows,
  format,
  unit = "money",
  label,
  onSelect,
  selected,
  max: maxRows = 12,
}: {
  rows: BarRow[];
  format: (v: number) => string;
  unit?: Unit;
  label: string;
  onSelect?: (key: string) => void;
  selected?: string | null;
  max?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const shown = rows.slice(0, maxRows);
  if (!shown.length) return <p className="fin-muted">Nothing in this period.</p>;
  const nameW = Math.min(170, Math.max(...shown.map((r) => textWidth(r.label, 12.5))) + 12);
  const valueW = Math.max(...shown.map((r) => textWidth(compact(r.value, unit), 12))) + 14;
  const top = Math.max(...shown.map((r) => Math.max(r.value, r.mark ?? 0)), 1);
  // notes sit at the row's right edge, so the bars stop short of the widest one
  const noteW = Math.max(0, ...shown.map((r) => (typeof r.note === "string" ? textWidth(r.note, 12) + 16 : r.note ? 60 : 0)));
  const barMax = Math.max(40, width - nameW - valueW - noteW - 8);
  const ROW = 30;
  const H = 16;
  const x = (v: number) => nameW + (Math.max(0, v) / top) * barMax;
  return (
    <div ref={ref} className="fin-chart" role="list" aria-label={label}>
      <svg width={width} height={shown.length * ROW} aria-hidden>
        {shown.map((r, i) => {
          const yy = i * ROW + (ROW - H) / 2;
          const on = hover === r.key || selected === r.key;
          const dim = (hover || selected) && !on;
          return (
            <g key={r.key} className={`fin-chart-mark ${dim ? "dim" : ""}`}>
              <text x={nameW - 10} y={yy + H / 2} dy="0.32em" textAnchor="end" className={`fin-chart-cat ${on ? "strong" : ""}`}>
                {r.label.length > 24 ? r.label.slice(0, 23) + "…" : r.label}
              </text>
              {r.value > 0 && <path d={barPath(nameW, x(r.value), yy, H)} style={{ fill: r.color }} />}
              {r.mark != null && r.mark > 0 && (
                <line x1={x(r.mark)} x2={x(r.mark)} y1={yy - 3} y2={yy + H + 3} style={{ stroke: "var(--fin-fg)" }} strokeWidth={2}>
                  <title>{`${r.markLabel ?? "Target"}: ${format(r.mark)}`}</title>
                </line>
              )}
              <text x={x(Math.max(r.value, r.mark ?? 0)) + 6} y={yy + H / 2} dy="0.32em" className="fin-chart-value">
                {compact(r.value, unit)}
              </text>
            </g>
          );
        })}
      </svg>
      {/* accessible, clickable rows laid over the drawing */}
      <div className="fin-bar-hits" style={{ top: 0 }}>
        {shown.map((r) => (
          <button
            key={r.key}
            role="listitem"
            className="fin-bar-hit"
            style={{ height: ROW }}
            onPointerEnter={() => setHover(r.key)}
            onPointerLeave={() => setHover(null)}
            onFocus={() => setHover(r.key)}
            onBlur={() => setHover(null)}
            onClick={() => onSelect?.(r.key)}
            disabled={!onSelect}
            aria-label={`${r.label}: ${format(r.value)}${r.mark ? `, ${r.markLabel ?? "target"} ${format(r.mark)}` : ""}`}
            title={`${r.label}: ${format(r.value)}`}
          >
            {r.note && <span className="fin-bar-note">{r.note}</span>}
          </button>
        ))}
      </div>
      {rows.length > maxRows && <p className="fin-caption">+ {rows.length - maxRows} more in the table view</p>}
    </div>
  );
}

export interface MeterRow {
  key: string;
  label: string;
  value: number;
  limit: number | null;
  /** Shown under the bar when there's no limit, e.g. "typical £120". */
  hint?: string;
  dot?: string;
}

/** Meter list: a name, a bar and a figure per row, bars aligned. The fill carries severity
 *  (accent -> warning -> danger) and a label says it too, so state is never colour-alone. */
export function MeterList({ rows, format, onSelect }: { rows: MeterRow[]; format: (v: number) => string; onSelect?: (key: string) => void }) {
  if (!rows.length) return <p className="fin-muted">No budgets yet: set them under Budgets.</p>;
  return (
    <ul className="fin-meters">
      {rows.map((r) => {
        const pct = r.limit ? (r.value / r.limit) * 100 : null;
        const state = pct == null ? "none" : pct > 100 ? "over" : pct >= 85 ? "near" : "ok";
        return (
          <li key={r.key} className={`fin-meter ${state}`}>
            <button className="fin-meter-name fin-link-plain" onClick={() => onSelect?.(r.key)} disabled={!onSelect}>
              {r.dot && <span className="fin-dot" style={{ background: r.dot }} />}
              {r.label}
            </button>
            <span className="fin-meter-fig">
              <strong>{format(r.value)}</strong>
              {r.limit ? <span className="fin-muted"> of {format(r.limit)}</span> : null}
            </span>
            <div
              className="fin-meter-track"
              role="meter"
              aria-label={r.label}
              aria-valuenow={r.value}
              aria-valuemin={0}
              aria-valuemax={r.limit ?? undefined}
            >
              {pct != null && <div className="fin-meter-fill" style={{ width: `${Math.min(100, pct)}%` }} />}
            </div>
            <span className="fin-meter-state">
              {state === "over" && <>▲ over by {format(r.value - (r.limit ?? 0))}</>}
              {state === "near" && <>● {format((r.limit ?? 0) - r.value)} left</>}
              {state === "ok" && <>{format((r.limit ?? 0) - r.value)} left</>}
              {state === "none" && (r.hint ?? "no budget")}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export interface Segment {
  key: string;
  label: string;
  value: number;
  color: string;
}

/** Tall segmented bar: one whole split into <= 6 parts, read at a glance. Each part prints its
 *  share where it fits; the legend names the parts; hover/focus gives name and amount. */
export function SegmentedBar({ parts, format, label }: { parts: Segment[]; format: (v: number) => string; label: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const shown = parts.filter((p) => p.value > 0);
  const total = shown.reduce((t, p) => t + p.value, 0);
  if (!total) return null;
  const GAP = 2;
  const usable = width - GAP * (shown.length - 1);
  let x = 0;
  const blocks = shown.map((p) => {
    const w = (p.value / total) * usable;
    const b = { ...p, x, w, share: Math.round((p.value / total) * 100) };
    x += w + GAP;
    return b;
  });
  const act = blocks.find((b) => b.key === hover);
  return (
    <div ref={ref} className="fin-chart fin-segbar">
      <svg width={width} height={28} role="img" aria-label={`${label}: ` + blocks.map((b) => `${b.label} ${format(b.value)} (${b.share}%)`).join(", ")}>
        {blocks.map((b) => (
          <g key={b.key} onPointerEnter={() => setHover(b.key)} onPointerLeave={() => setHover(null)}>
            <rect x={b.x} y={0} width={Math.max(1, b.w)} height={28} rx={4} style={{ fill: b.color }} className={`fin-chart-mark ${hover && hover !== b.key ? "dim" : ""}`} />
            {b.w > textWidth(`${b.share}%`, 12) + 14 && (
              <text x={b.x + 7} y={14} dy="0.34em" className={`fin-seg-label ${b.color.includes("p3") ? "dark" : ""}`}>
                {b.share}%
              </text>
            )}
          </g>
        ))}
      </svg>
      <ul className="fin-legend">
        {blocks.map((b) => (
          <li key={b.key} className={act?.key === b.key ? "strong" : ""}>
            <span className="fin-swatch" style={{ background: b.color }} />
            {b.label} <span className="fin-muted">{format(b.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
