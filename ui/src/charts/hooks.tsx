import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

/** The rendered width of an element, kept up to date (charts draw at real pixel size so text
 *  and strokes stay crisp instead of scaling with a viewBox). */
export function useWidth<T extends HTMLElement>(fallback = 600) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(fallback);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth || fallback);
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width) || fallback));
    ro.observe(el);
    return () => ro.disconnect();
  }, [fallback]);
  return [ref, width] as const;
}

/** A chart tooltip: the value leads, the label follows. Positioned inside the chart's box and
 *  kept within its width. Content is rendered by React, so scraped text is never parsed as HTML. */
export function ChartTip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  const TIP = 240; // max width (charts.css)
  const left = x + 16 + TIP <= width ? x + 16 : Math.max(4, x - 16 - TIP);
  return (
    <div className="fin-chart-tip" style={{ left, top: Math.max(0, y) }} role="status">
      {children}
    </div>
  );
}
