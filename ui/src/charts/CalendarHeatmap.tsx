import { useState } from "react";
import { ChartTip, useWidth } from "./hooks";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// Five ordinal steps of one hue (more = darker); the lightest still clears the surface.
const STEPS = [22, 40, 58, 78, 100];

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Spending per day as a calendar: weeks run left to right, weekdays top to bottom, so both
 *  spikes and weekly habits show. One hue, five steps by quantile; a scale legend; each row ends
 *  with that weekday's average. */
export function CalendarHeatmap({
  from,
  to,
  values,
  format,
  label,
}: {
  from: string;
  to: string;
  values: Record<string, number>;
  format: (v: number) => string;
  label: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ d: string; v: number; x: number; y: number } | null>(null);
  const start = new Date(from + "T00:00:00");
  const end = new Date(to + "T00:00:00");
  const first = new Date(start);
  first.setDate(first.getDate() - ((first.getDay() + 6) % 7)); // back to Monday
  const days: { d: Date; key: string; week: number; dow: number }[] = [];
  for (let d = new Date(first), i = 0; d <= end; d.setDate(d.getDate() + 1), i++) {
    days.push({ d: new Date(d), key: iso(d), week: Math.floor(i / 7), dow: i % 7 });
  }
  const weeks = (days[days.length - 1]?.week ?? 0) + 1;
  const nonZero = Object.values(values).filter((v) => v > 0).sort((a, b) => a - b);
  const q = (p: number) => nonZero[Math.min(nonZero.length - 1, Math.floor(p * nonZero.length))] ?? 0;
  const cuts = [q(0.2), q(0.4), q(0.6), q(0.8)];
  const step = (v: number) => (v <= 0 ? -1 : cuts.filter((c) => v > c).length);
  const left = 34;
  const right = 78;
  const top = 18;
  const cell = Math.max(8, Math.min(18, Math.floor((width - left - right) / weeks) - 2));
  const pitch = cell + 2;
  const height = top + pitch * 7 + 4;
  const avg = DAYS.map((_, dow) => {
    const inRange = days.filter((x) => x.dow === dow && x.d >= start && x.d <= end);
    return inRange.length ? inRange.reduce((t, x) => t + (values[x.key] ?? 0), 0) / inRange.length : 0;
  });
  const maxAvg = Math.max(...avg);

  return (
    <div ref={ref} className="fin-chart" style={{ height: height + 34 }}>
      <svg width={width} height={height} role="img" aria-label={label} onPointerLeave={() => setHover(null)}>
        {DAYS.map((d, i) =>
          i % 2 === 0 ? (
            <text key={d} x={left - 8} y={top + i * pitch + cell / 2} dy="0.32em" textAnchor="end" className="fin-chart-tick">
              {d}
            </text>
          ) : null,
        )}
        {days
          // a month's name over the week it starts in (the first, partial week only if there's room)
          .filter((x) => x.dow === 0 && (x.d.getDate() <= 7 || (x.week === 0 && x.d.getDate() <= 20)))
          .map((x) => (
            <text key={x.key} x={left + x.week * pitch} y={top - 6} className="fin-chart-tick">
              {MONTHS[x.d.getMonth()]}
            </text>
          ))}
        {days.map((x) => {
          if (x.d < start || x.d > end) return null;
          const v = values[x.key] ?? 0;
          const s = step(v);
          const cx = left + x.week * pitch;
          const cy = top + x.dow * pitch;
          return (
            <rect
              key={x.key}
              x={cx}
              y={cy}
              width={cell}
              height={cell}
              rx={2}
              style={{ fill: s < 0 ? "var(--fin-empty-cell)" : `color-mix(in srgb, var(--fin-seq) ${STEPS[s]}%, var(--fin-surface))` }}
              className={`fin-heat-cell ${hover?.d === x.key ? "on" : ""}`}
              onPointerEnter={() => setHover({ d: x.key, v, x: cx, y: cy })}
            />
          );
        })}
        {avg.map((a, i) => (
          <g key={i}>
            <rect x={width - right + 8} y={top + i * pitch + 2} width={Math.max(1, (a / (maxAvg || 1)) * 30)} height={cell - 4} rx={2} style={{ fill: "var(--fin-muted-mark)" }} />
            <text x={width - right + 44} y={top + i * pitch + cell / 2} dy="0.32em" className="fin-chart-tick">
              {format(a)}
            </text>
          </g>
        ))}
        <text x={width - right + 8} y={top - 6} className="fin-chart-tick">
          avg/day
        </text>
      </svg>
      <div className="fin-heat-scale" aria-hidden>
        <span className="fin-muted">Less</span>
        <span className="fin-heat-swatch" style={{ background: "var(--fin-empty-cell)" }} title="nothing" />
        {STEPS.map((p, i) => (
          <span key={p} className="fin-heat-swatch" style={{ background: `color-mix(in srgb, var(--fin-seq) ${p}%, var(--fin-surface))` }} title={i < 4 ? `up to ${format(cuts[i])}` : `over ${format(cuts[3])}`} />
        ))}
        <span className="fin-muted">More</span>
        {nonZero.length > 0 && <span className="fin-muted fin-heat-range">· darkest = over {format(cuts[3])} a day</span>}
      </div>
      {hover && (
        <ChartTip x={hover.x} y={hover.y - 10} width={width}>
          <strong>{format(hover.v)}</strong>
          <span>{new Date(hover.d + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" })}</span>
        </ChartTip>
      )}
    </div>
  );
}
