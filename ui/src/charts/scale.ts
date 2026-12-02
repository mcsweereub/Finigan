import { formats } from "./currency";
// Shared chart arithmetic: clean axis ticks and the number styles axes use.

/** Round tick values covering [min, max]: steps of 1, 2 or 5 × 10^n. */
export function niceTicks(min: number, max: number, count = 5): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [0, 1];
  if (min === max) {
    const pad = Math.abs(min) * 0.1 || 1;
    min -= pad;
    max += pad;
  }
  const raw = (max - min) / Math.max(1, count);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const f = raw / mag;
  const step = (f >= 7.5 ? 10 : f >= 3.5 ? 5 : f >= 1.5 ? 2 : 1) * mag;
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const out: number[] = [];
  for (let v = lo; v <= hi + step / 2; v += step) out.push(Math.abs(v) < step / 1e6 ? 0 : Number(v.toPrecision(12)));
  return out;
}

const NUM_COMPACT = new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 });
const NUM_WHOLE = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });

export type Unit = "money" | "count" | "percent";

/** One label style per axis: values in full below 10,000, compact (£2.5M, 12K) above. */
export function axisFormatter(ticks: number[], unit: Unit): (v: number) => string {
  if (unit === "percent") return (v) => `${v < 0 ? "−" : ""}${Math.abs(v).toFixed(0)}%`;
  const big = ticks.some((t) => Math.abs(t) >= 10_000);
  const m = formats();
  const f = unit === "money" ? (big ? m.compact : m.whole) : big ? NUM_COMPACT : NUM_WHOLE;
  return (v) => (v < 0 ? "−" + f.format(-v) : f.format(v));
}

/** Compact value for direct labels (£2.5M, 1.2K, 840). */
export function compact(v: number, unit: Unit): string {
  if (unit === "percent") return `${v.toFixed(0)}%`;
  // below 1,000 a decimal adds nothing to a label (£863, not £863.2)
  const m = formats();
  const f = Math.abs(v) < 1000 ? (unit === "money" ? m.whole : NUM_WHOLE) : unit === "money" ? m.compact : NUM_COMPACT;
  return (v < 0 ? "−" : "") + f.format(Math.abs(v));
}

/** Rough text width (px) for laying out axis labels before they render. */
export const textWidth = (s: string, size = 12) => s.length * size * 0.58;

/** Path for a column with a 4px rounded data end and a square baseline end. */
export function columnPath(x: number, w: number, base: number, top: number, r = 4): string {
  const h = Math.abs(base - top);
  const rr = Math.min(r, w / 2, h);
  if (top <= base) {
    // grows up
    return `M${x},${base}V${top + rr}Q${x},${top} ${x + rr},${top}H${x + w - rr}Q${x + w},${top} ${x + w},${top + rr}V${base}Z`;
  }
  // grows down (a negative value)
  return `M${x},${base}V${top - rr}Q${x},${top} ${x + rr},${top}H${x + w - rr}Q${x + w},${top} ${x + w},${top - rr}V${base}Z`;
}

/** Path for a horizontal bar from x0 with a 4px rounded data end (right) and a square baseline end. */
export function barPath(x0: number, x1: number, y: number, h: number, r = 4): string {
  const w = Math.max(0, x1 - x0);
  const rr = Math.min(r, h / 2, w);
  return `M${x0},${y}H${x1 - rr}Q${x1},${y} ${x1},${y + rr}V${y + h - rr}Q${x1},${y + h} ${x1 - rr},${y + h}H${x0}Z`;
}
