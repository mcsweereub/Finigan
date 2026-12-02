import { useState, type ReactNode } from "react";

export interface LegendItem {
  label: string;
  color: string;
  /** How the swatch mirrors the mark: a block for bars/areas, a stroke for lines. */
  shape?: "rect" | "line" | "dash" | "band";
}

/** Legend: identity is never colour-alone, and text keeps the text colour (the swatch carries hue). */
export function Legend({ items }: { items: LegendItem[] }) {
  if (items.length < 2) return null;
  return (
    <ul className="fin-legend" aria-label="Legend">
      {items.map((it) => (
        <li key={it.label}>
          <span className={`fin-swatch fin-swatch-${it.shape ?? "rect"}`} style={{ background: it.shape === "line" || it.shape === "dash" ? undefined : it.color, borderColor: it.color, color: it.color }} />
          {it.label}
        </li>
      ))}
    </ul>
  );
}

export interface Column<T> {
  label: string;
  value: (row: T) => ReactNode;
  num?: boolean;
}

/** The table twin every chart has: the same numbers, readable without hover or colour. */
export function DataTable<T>({ rows, columns, caption }: { rows: T[]; columns: Column<T>[]; caption?: string }) {
  return (
    <div className="fin-table-wrap">
      <table className="fin-table">
        {caption && <caption>{caption}</caption>}
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.label} className={c.num ? "num" : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c.label} className={c.num ? "num" : undefined}>
                  {c.value(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A chart with its title, one-line reading guide, legend and a chart/table switch. */
export function ChartCard({
  title,
  caption,
  legend,
  table,
  actions,
  children,
  className,
  loading,
}: {
  title: string;
  caption?: ReactNode;
  legend?: LegendItem[];
  table?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  loading?: boolean;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <figure className={`fin-card fin-figure ${className ?? ""} ${loading ? "is-loading" : ""}`}>
      <figcaption>
        <div className="fin-figure-head">
          <h3>{title}</h3>
          <div className="fin-figure-actions">
            {actions}
            {table && (
              <button className="fin-quiet fin-small" onClick={() => setAsTable((t) => !t)} aria-pressed={asTable}>
                {asTable ? "Chart" : "Table"}
              </button>
            )}
          </div>
        </div>
        {caption && <p className="fin-caption">{caption}</p>}
      </figcaption>
      {!asTable && legend && <Legend items={legend} />}
      {asTable ? table : children}
    </figure>
  );
}
