import { useState, type KeyboardEvent } from "react";
import { ChartTip, useWidth } from "./hooks";
import { axisFormatter, compact, niceTicks, textWidth, type Unit } from "./scale";

export interface LineSeries {
  id: string;
  label: string;
  color: string;
  values: (number | null)[];
  /** Index from which the line is a projection: drawn dashed from there on. */
  projectFrom?: number;
  /** Context series are thinner, so the main one reads first (emphasis). */
  emphasis?: "main" | "context";
  /** A ~10% wash under the line (only when the axis starts at zero). */
  area?: boolean;
}

export interface RefLine {
  value: number;
  label: string;
  color: string;
}

export interface Marker {
  index: number;
  value: number;
  label: string;
  detail?: string;
}

/** Several measures in the same unit over the same x positions, on one axis. Hover or arrow keys
 *  move a crosshair; the tooltip lists every series at that x. End labels name up to four series
 *  where they don't collide (the legend always does). */
export function LineChart({
  labels,
  details,
  series,
  band,
  refs = [],
  markers = [],
  unit = "money",
  format,
  height = 260,
  label,
  zeroBased = true,
}: {
  labels: string[];
  details?: string[];
  series: LineSeries[];
  band?: { low: (number | null)[]; high: (number | null)[]; color: string; label: string };
  refs?: RefLine[];
  markers?: Marker[];
  unit?: Unit;
  format: (v: number) => string;
  height?: number;
  label: string;
  zeroBased?: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const all = [
    ...series.flatMap((s) => s.values),
    ...(band ? [...band.low, ...band.high] : []),
    ...refs.map((r) => r.value),
    ...markers.map((m) => m.value),
  ].filter((v): v is number => v != null && Number.isFinite(v));
  if (!all.length || !labels.length) return null;
  let lo = Math.min(...all);
  let hi = Math.max(...all);
  if (zeroBased) {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, 0);
  }
  const ticks = niceTicks(lo, hi, height >= 220 ? 5 : 3);
  const fmtAxis = axisFormatter(ticks, unit);
  const y0 = ticks[0];
  const y1 = ticks[ticks.length - 1];
  const endLabels = series.length <= 4;
  const endW = endLabels ? Math.min(120, Math.max(...series.map((s) => textWidth(s.label, 12))) + 14) : 14;
  const m = { top: 16, right: endW, bottom: 28, left: 10 + Math.max(...ticks.map((t) => textWidth(fmtAxis(t), 11.5))) };
  const iw = Math.max(60, width - m.left - m.right);
  const ih = height - m.top - m.bottom;
  const n = labels.length;
  const x = (i: number) => m.left + (n === 1 ? iw / 2 : (i / (n - 1)) * iw);
  const y = (v: number) => m.top + ih - ((v - y0) / (y1 - y0 || 1)) * ih;
  const every = Math.max(1, Math.ceil((Math.max(...labels.map((l) => textWidth(l, 11.5))) + 14) / (iw / Math.max(1, n - 1))));

  const path = (vals: (number | null)[], from = 0, to = n - 1) => {
    let d = "";
    let pen = false;
    for (let i = from; i <= to; i++) {
      const v = vals[i];
      if (v == null) {
        pen = false;
        continue;
      }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    }
    return d;
  };
  const bandPath = () => {
    if (!band) return "";
    const idx = band.low.map((v, i) => (v != null && band.high[i] != null ? i : -1)).filter((i) => i >= 0);
    if (idx.length < 2) return "";
    return (
      idx.map((i, k) => `${k ? "L" : "M"}${x(i).toFixed(1)},${y(band.high[i]!).toFixed(1)}`).join("") +
      [...idx].reverse().map((i) => `L${x(i).toFixed(1)},${y(band.low[i]!).toFixed(1)}`).join("") +
      "Z"
    );
  };
  const lastIdx = (vals: (number | null)[]) => vals.map((v) => v != null).lastIndexOf(true);

  // End labels: placed at each series' last value; dropped when two would overlap.
  const ends = series
    .map((s) => ({ s, i: lastIdx(s.values) }))
    .filter((e) => e.i >= 0)
    .map((e) => ({ ...e, y: y(e.s.values[e.i]!) }))
    .sort((a, b) => a.y - b.y);
  const clash = ends.some((e, k) => k > 0 && e.y - ends[k - 1].y < 14);

  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    setActive((a) => Math.max(0, Math.min(n - 1, (a ?? n - 1) + (e.key === "ArrowLeft" ? -1 : 1))));
  };
  const pick = (clientX: number, svg: SVGSVGElement) => {
    const r = svg.getBoundingClientRect();
    const px = clientX - r.left;
    const i = n === 1 ? 0 : Math.round(((px - m.left) / iw) * (n - 1));
    setActive(Math.max(0, Math.min(n - 1, i)));
  };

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
        onPointerMove={(e) => pick(e.clientX, e.currentTarget)}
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
            <text key={i} x={x(i)} y={height - 8} textAnchor={i === 0 && n > 1 ? "start" : i === n - 1 && n > 1 ? "end" : "middle"} className="fin-chart-tick">
              {l}
            </text>
          ) : null,
        )}
        {band && <path d={bandPath()} style={{ fill: band.color }} opacity={0.12} />}
        {refs.map((r) => (
          <g key={r.label}>
            <line x1={m.left} x2={m.left + iw} y1={y(r.value)} y2={y(r.value)} style={{ stroke: r.color }} strokeWidth={1} shapeRendering="crispEdges" />
            <text x={m.left + 4} y={y(r.value) - 5} className="fin-chart-reflabel">
              {r.label}
            </text>
          </g>
        ))}
        {series.map((s) => {
          const w = s.emphasis === "context" ? 1.5 : 2;
          const split = s.projectFrom != null && s.projectFrom < n;
          const solid = path(s.values, 0, split ? s.projectFrom! : n - 1);
          const dashed = split ? path(s.values, s.projectFrom!, n - 1) : "";
          const vals = s.values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
          const area =
            s.area && vals.length > 1 && y0 <= 0
              ? `M${x(vals[0][0])},${y(Math.max(y0, 0))}` + vals.map(([i, v]) => `L${x(i)},${y(v)}`).join("") + `L${x(vals[vals.length - 1][0])},${y(Math.max(y0, 0))}Z`
              : "";
          return (
            <g key={s.id}>
              {area && <path d={area} style={{ fill: s.color }} opacity={0.1} />}
              <path d={solid} fill="none" style={{ stroke: s.color }} strokeWidth={w} strokeLinejoin="round" strokeLinecap="round" />
              {dashed && <path d={dashed} fill="none" style={{ stroke: s.color }} strokeWidth={w} strokeDasharray="5 4" strokeLinecap="round" />}
            </g>
          );
        })}
        {markers.map((mk, k) => (
          <circle key={k} cx={x(mk.index)} cy={y(mk.value)} r={4.5} style={{ fill: "var(--fin-fg)", stroke: "var(--fin-surface)" }} strokeWidth={2}>
            <title>{`${mk.label}: ${format(mk.value)}`}</title>
          </circle>
        ))}
        {active != null && (
          <>
            <line x1={x(active)} x2={x(active)} y1={m.top} y2={m.top + ih} className="fin-chart-cross" />
            {series.map((s) =>
              s.values[active] != null ? (
                <circle key={s.id} cx={x(active)} cy={y(s.values[active]!)} r={4.5} style={{ fill: s.color, stroke: "var(--fin-surface)" }} strokeWidth={2} />
              ) : null,
            )}
          </>
        )}
        {endLabels &&
          !clash &&
          ends.map((e) => (
            <g key={e.s.id}>
              <circle cx={x(e.i)} cy={e.y} r={4} style={{ fill: e.s.color, stroke: "var(--fin-surface)" }} strokeWidth={2} />
              <text x={x(e.i) + 8} y={e.y} dy="0.32em" className="fin-chart-endlabel">
                {e.s.label}
              </text>
            </g>
          ))}
        {endLabels &&
          clash &&
          ends.map((e) => <circle key={e.s.id} cx={x(e.i)} cy={e.y} r={4} style={{ fill: e.s.color, stroke: "var(--fin-surface)" }} strokeWidth={2} />)}
      </svg>
      {active != null && (
        <ChartTip x={x(active)} y={m.top} width={width}>
          <span>{details?.[active] ?? labels[active]}</span>
          <ul>
            {series.map((s) =>
              s.values[active] != null ? (
                <li key={s.id}>
                  <span className="fin-tip-key" style={{ background: s.color }} />
                  <strong>{format(s.values[active]!)}</strong> {s.label}
                </li>
              ) : null,
            )}
            {band && band.low[active] != null && (
              <li>
                <span className="fin-tip-key fin-tip-band" style={{ background: band.color }} />
                {compact(band.low[active]!, unit)} – {compact(band.high[active]!, unit)} {band.label}
              </li>
            )}
            {markers
              .filter((mk) => mk.index === active)
              .map((mk, k) => (
                <li key={k}>
                  <span className="fin-tip-key" style={{ background: "var(--fin-fg)" }} />
                  {mk.label}
                  {mk.detail ? ` · ${mk.detail}` : ""}
                </li>
              ))}
          </ul>
        </ChartTip>
      )}
    </div>
  );
}
