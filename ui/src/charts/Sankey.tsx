import { useState } from "react";
import { ChartTip, useWidth } from "./hooks";
import { textWidth } from "./scale";

export interface SankeyNode {
  id: string;
  label: string;
  column: number;
  color: string;
}
export interface SankeyLink {
  source: string;
  target: string;
  value: number;
}

interface Placed extends SankeyNode {
  value: number;
  x: number;
  y: number;
  h: number;
}

/** Flows between columns of nodes (e.g. donor -> kind of recipient -> recipient). Band width is
 *  proportional to the amount. Nodes keep the order given (largest first reads best). Labels sit
 *  outside the outer columns and beside the inner ones; hover a band or node for its amount. */
export function Sankey({
  nodes,
  links,
  format,
  label,
  linkColor = "var(--fin-muted-mark)",
}: {
  nodes: SankeyNode[];
  links: SankeyLink[];
  format: (v: number) => string;
  label: string;
  linkColor?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ x: number; y: number; title: string; value: number } | null>(null);
  const [focus, setFocus] = useState<string | null>(null);

  const columns = Math.max(...nodes.map((n) => n.column)) + 1;
  const inflow = new Map<string, number>();
  const outflow = new Map<string, number>();
  for (const l of links) {
    outflow.set(l.source, (outflow.get(l.source) ?? 0) + l.value);
    inflow.set(l.target, (inflow.get(l.target) ?? 0) + l.value);
  }
  const value = (id: string) => Math.max(inflow.get(id) ?? 0, outflow.get(id) ?? 0);
  const byCol = Array.from({ length: columns }, (_, c) => nodes.filter((n) => n.column === c && value(n.id) > 0));
  const most = Math.max(...byCol.map((c) => c.length));

  const NODE_W = 10;
  const GAP = 16;
  const height = Math.max(180, most * 34 + 20);
  const labelW = (ns: SankeyNode[]) => Math.min(260, Math.max(60, ...ns.map((n) => textWidth(n.label, 12.5))) + 16);
  const left = labelW(byCol[0]);
  const right = labelW(byCol[columns - 1]) + 70; // name + amount
  const inner = Math.max(120, width - left - right);
  const colX = (c: number) => left + (columns === 1 ? 0 : (c / (columns - 1)) * (inner - NODE_W));
  const k = Math.min(
    ...byCol.map((col) => (height - 20 - GAP * (col.length - 1)) / col.reduce((s, n) => s + value(n.id), 0)),
  );

  const placed = new Map<string, Placed>();
  byCol.forEach((col, c) => {
    const total = col.reduce((s, n) => s + Math.max(2, value(n.id) * k), 0) + GAP * (col.length - 1);
    let y = 10 + (height - 20 - total) / 2;
    for (const n of col) {
      const h = Math.max(2, value(n.id) * k);
      placed.set(n.id, { ...n, value: value(n.id), x: colX(c), y, h });
      y += h + GAP;
    }
  });

  // Stack each node's bands in the order of the node at the other end, so bands don't cross needlessly.
  const outY = new Map<string, number>();
  const inY = new Map<string, number>();
  const sorted = links
    .filter((l) => placed.has(l.source) && placed.has(l.target) && l.value > 0)
    .sort(
      (a, b) => placed.get(a.target)!.y - placed.get(b.target)!.y || placed.get(a.source)!.y - placed.get(b.source)!.y,
    );
  const bands = sorted.map((l) => {
    const s = placed.get(l.source)!;
    const t = placed.get(l.target)!;
    const w = Math.max(1, l.value * k);
    const sy = s.y + (outY.get(s.id) ?? 0);
    outY.set(s.id, (outY.get(s.id) ?? 0) + w);
    return { l, s, t, w, sy, ty: 0 };
  });
  [...bands]
    .sort((a, b) => a.s.y - b.s.y)
    .forEach((b) => {
      b.ty = b.t.y + (inY.get(b.t.id) ?? 0);
      inY.set(b.t.id, (inY.get(b.t.id) ?? 0) + b.w);
    });

  const bandPath = (b: (typeof bands)[number]) => {
    const x0 = b.s.x + NODE_W;
    const x1 = b.t.x;
    const xm = (x0 + x1) / 2;
    return (
      `M${x0},${b.sy}C${xm},${b.sy} ${xm},${b.ty} ${x1},${b.ty}` +
      `V${b.ty + b.w}C${xm},${b.ty + b.w} ${xm},${b.sy + b.w} ${x0},${b.sy + b.w}Z`
    );
  };
  const touches = (b: (typeof bands)[number]) => focus == null || b.s.id === focus || b.t.id === focus;
  const short = (s: string, n = 34) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

  return (
    <div ref={ref} className="fin-chart" style={{ height }} onPointerLeave={() => (setHover(null), setFocus(null))}>
      <svg width={width} height={height} role="img" aria-label={label}>
        {bands.map((b, i) => (
          <path
            key={i}
            d={bandPath(b)}
            style={{ fill: (b.s.column === 0 ? b.s.color : b.t.color) || linkColor }}
            className={`fin-sankey-band ${touches(b) ? "" : "dim"}`}
            onPointerMove={(e) => {
              const r = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
              setHover({
                x: e.clientX - r.left,
                y: e.clientY - r.top - 20,
                title: `${b.s.label} → ${b.t.label}`,
                value: b.l.value,
              });
            }}
            onPointerLeave={() => setHover(null)}
          />
        ))}
        {[...placed.values()].map((n) => {
          const last = n.column === columns - 1;
          const first = n.column === 0;
          const tx = first ? n.x - 8 : n.x + NODE_W + 8;
          const anchor = first ? "end" : "start";
          return (
            <g
              key={n.id}
              onPointerEnter={() => setFocus(n.id)}
              onPointerMove={() => setHover({ x: n.x, y: n.y - 10, title: n.label, value: n.value })}
              onPointerLeave={() => (setFocus(null), setHover(null))}
            >
              <rect x={n.x - 4} y={n.y - 3} width={NODE_W + 8} height={n.h + 6} fill="transparent" />
              <rect x={n.x} y={n.y} width={NODE_W} height={n.h} rx={2} style={{ fill: n.color }} />
              {
                <text x={tx} y={n.y + n.h / 2} dy="0.32em" textAnchor={anchor} className="fin-sankey-label">
                  <title>{n.label}</title>
                  {short(n.label, first || last ? 40 : 24)}
                  {last && <tspan className="fin-sankey-value"> {format(n.value)}</tspan>}
                </text>
              }
            </g>
          );
        })}
      </svg>
      {hover && (
        <ChartTip x={hover.x} y={hover.y} width={width}>
          <strong>{format(hover.value)}</strong>
          <span>{hover.title}</span>
        </ChartTip>
      )}
    </div>
  );
}
