import { useState, type KeyboardEvent } from "react";
import { ChartTip, useWidth } from "./hooks";
import { axisFormatter, columnPath, compact, niceTicks, textWidth, type Unit } from "./scale";

export interface ColumnSeries {
  id: string;
  label: string;
  color: string;
  values: number[];
  /** Drawn below the zero line (money out in a cash-flow chart). Values stay positive. */
  below?: boolean;
}

/** Columns per period, stacked when there are several series (2px surface gaps between
 *  segments, a 4px rounded data end on the outermost one). Series marked `below` stack downward
 *  from zero, so money in and money out share one axis. An optional `net` is drawn as a dot.
 *  The whole column is the hover target; the tooltip lists every series. */
export function ColumnChart({
  labels,
  details,
  series,
  net,
  netLabel = "Net",
  dim,
  unit = "money",
  format,
  height = 260,
  label,
  totalLabel = true,
  onSelect,
}: {
  labels: string[];
  details?: string[];
  series: ColumnSeries[];
  net?: (number | null)[];
  netLabel?: string;
  /** Indexes drawn lighter (a partial month, a forecast). */
  dim?: number[];
  unit?: Unit;
  format: (v: number) => string;
  height?: number;
  label: string;
  totalLabel?: boolean;
  onSelect?: (index: number) => void;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const n = labels.length;
  if (!n) return null;
  const up = labels.map((_, i) => series.filter((s) => !s.below).reduce((t, s) => t + Math.max(0, s.values[i] ?? 0), 0));
  const down = labels.map((_, i) => series.filter((s) => s.below).reduce((t, s) => t + Math.max(0, s.values[i] ?? 0), 0));
  const nets = (net ?? []).filter((v): v is number => v != null);
  const hi = Math.max(0, ...up, ...nets);
  const lo = Math.min(0, ...down.map((d) => -d), ...nets);
  const ticks = niceTicks(lo, hi, height >= 220 ? 5 : 3);
  const fmtAxis = axisFormatter(ticks, unit);
  const y0 = ticks[0];
  const y1 = ticks[ticks.length - 1];
  const m = { top: 20, right: 8, bottom: 28, left: 10 + Math.max(...ticks.map((t) => textWidth(fmtAxis(t), 11.5))) };
  const iw = Math.max(60, width - m.left - m.right);
  const ih = height - m.top - m.bottom;
  const band = iw / n;
  const cx = (i: number) => m.left + band * (i + 0.5);
  const y = (v: number) => m.top + ih - ((v - y0) / (y1 - y0 || 1)) * ih;
  const colW = Math.min(24, band * 0.62);
  const every = Math.max(1, Math.ceil((Math.max(...labels.map((l) => textWidth(l, 11.5))) + 10) / band));
  const GAP = 2;
  const stacked = series.length > 1;
  // One value labelled on the chart: the largest column total (single direction charts only).
  const labelIdx = totalLabel && !series.some((s) => s.below) ? up.indexOf(Math.max(...up)) : -1;

  const segments: { d: string; color: string; i: number }[] = [];
  for (let i = 0; i < n; i++) {
    for (const dir of ["up", "down"] as const) {
      const list = series.filter((s) => (dir === "down") === !!s.below && (s.values[i] ?? 0) > 0);
      let acc = 0;
      list.forEach((s, k) => {
        const v = s.values[i];
        const outer = k === list.length - 1;
        const a = dir === "up" ? y(acc) : y(-acc);
        acc += v;
        const b = dir === "up" ? y(acc) : y(-acc);
        // inner segments give up 2px at their outer edge: the surface gap between stacked fills
        const gapB = stacked && !outer ? (dir === "up" ? GAP : -GAP) : 0;
        const top = b + gapB;
        if (Math.abs(top - a) < 0.5) return;
        const x0 = cx(i) - colW / 2;
        const d = outer
          ? columnPath(x0, colW, a, top)
          : `M${x0},${a}V${top}H${x0 + colW}V${a}Z`;
        segments.push({ d, color: s.color, i });
      });
    }
  }

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Enter" && active != null && onSelect) return onSelect(active);
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    setActive((a) => Math.max(0, Math.min(n - 1, (a ?? n - 1) + (e.key === "ArrowLeft" ? -1 : 1))));
  };
  const act = active;

  return (
    <div ref={ref} className="fin-chart" style={{ height }}>
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={label}
        tabIndex={0}
        onKeyDown={onKey}
        onFocus={() => setActive(n - 1)}
        onBlur={() => setActive(null)}
        onPointerLeave={() => setActive(null)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={m.left} x2={m.left + iw} y1={y(t)} y2={y(t)} className={t === 0 ? "fin-chart-zero" : "fin-chart-grid"} />
            <text x={m.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="fin-chart-tick">
              {fmtAxis(t)}
            </text>
          </g>
        ))}
        {labels.map((l, i) =>
          i % every === (n - 1) % every ? (
            <text key={i} x={cx(i)} y={height - 8} textAnchor="middle" className="fin-chart-tick">
              {l}
            </text>
          ) : null,
        )}
        {segments.map((s, k) => (
          <path
            key={k}
            d={s.d}
            style={{ fill: s.color }}
            className={`fin-chart-mark ${act != null && act !== s.i ? "dim" : ""} ${dim?.includes(s.i) ? "faint" : ""}`}
          />
        ))}
        {net?.map((v, i) =>
          v == null ? null : (
            <g key={i}>
              <line x1={cx(i) - colW / 2 - 3} x2={cx(i) + colW / 2 + 3} y1={y(v)} y2={y(v)} style={{ stroke: "var(--fin-fg)" }} strokeWidth={2} strokeLinecap="round" />
            </g>
          ),
        )}
        {labelIdx >= 0 && act == null && up[labelIdx] > 0 && (
          <text x={cx(labelIdx)} y={y(up[labelIdx]) - 7} textAnchor="middle" className="fin-chart-label">
            {compact(up[labelIdx], unit)}
          </text>
        )}
        {labels.map((_, i) => (
          <rect
            key={i}
            x={m.left + band * i}
            y={m.top}
            width={band}
            height={ih}
            fill="transparent"
            style={{ cursor: onSelect ? "pointer" : undefined }}
            onPointerEnter={() => setActive(i)}
            onPointerMove={() => setActive(i)}
            onClick={() => onSelect?.(i)}
          />
        ))}
      </svg>
      {act != null && (
        <ChartTip x={cx(act)} y={Math.min(y(up[act]), height - 120) - 10} width={width}>
          <span>{details?.[act] ?? labels[act]}</span>
          <ul>
            {[...series].reverse().map((s) =>
              (s.values[act] ?? 0) !== 0 ? (
                <li key={s.id}>
                  <span className="fin-tip-key" style={{ background: s.color }} />
                  <strong>{format(s.values[act])}</strong> {s.label}
                </li>
              ) : null,
            )}
            {stacked && !series.some((s) => s.below) && (
              <li className="fin-tip-total">
                <strong>{format(up[act])}</strong> total
              </li>
            )}
            {net && net[act] != null && (
              <li className="fin-tip-total">
                <span className="fin-tip-key" style={{ background: "var(--fin-fg)" }} />
                <strong>{format(net[act]!)}</strong> {netLabel}
              </li>
            )}
          </ul>
        </ChartTip>
      )}
    </div>
  );
}
