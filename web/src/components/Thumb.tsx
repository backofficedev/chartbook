import { useEffect, useRef, useState } from "react";
import { useNativePlot, type Rec } from "../data";

/** How small a card draws a chart: its file is laid out at 1/SCALE the card's size, then shrunk to fit. */
const SCALE = 0.3;

/**
 * A chart card's picture: the chart's own file, as the pipeline made it, shrunk into the card.
 * Sandboxed as on its page (scripts, no same origin) and inert (no focus, no clicks: the card
 * stays one link). The frame exists only while the card is on or near the screen, so a page of
 * hundreds of charts runs only the few in view. A chart too large for its page, or without a
 * file, is the writer's line picture.
 */
export function ChartPreview({ r, height = 120 }: { r: Rec; height?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  const framed = Boolean(r.file) && !r.too_large && !useNativePlot(r);
  useEffect(() => {
    if (!framed || !box.current) return;
    const io = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { rootMargin: "300px 0px" });
    io.observe(box.current);
    return () => io.disconnect();
  }, [framed]);
  if (!framed) return <Thumb r={r} height={height} />;
  return (
    <div ref={box} className="cb-chart-frame relative overflow-hidden rounded-t-md" style={{ height }} aria-hidden inert>
      {near && (
        <iframe
          src={r.file}
          title=""
          tabIndex={-1}
          sandbox="allow-scripts"
          className="pointer-events-none absolute left-0 top-0 origin-top-left border-0"
          style={{ width: `${100 / SCALE}%`, height: height / SCALE, transform: `scale(${SCALE})` }}
        />
      )}
    </div>
  );
}

export function Thumb({ r, height = 120 }: { r: Rec; height?: number }) {
  const lines: { pts: [number, number][]; bar?: boolean; mode?: string }[] = r.thumb ?? [];
  const W = 320;
  const H = height;
  const pad = 10;
  const x = (v: number) => pad + v * (W - pad * 2);
  const y = (v: number) => H - pad - v * (H - pad * 2);
  if (!lines.length) return <div style={{ height }} className="bg-surface-2" />;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="block w-full" style={{ height }} aria-hidden>
      {[0.25, 0.5, 0.75].map((g) => (
        <line key={g} x1={0} x2={W} y1={y(g)} y2={y(g)} stroke="var(--line)" strokeWidth={1} vectorEffect="non-scaling-stroke" />
      ))}
      {lines.map((l, i) => {
        const color = `var(--s${(i % 8) + 1})`;
        if (l.bar) {
          const w = Math.max(1, ((W - pad * 2) / l.pts.length) * 0.7);
          return (
            <g key={i} opacity={0.55}>
              {l.pts.map(([a, b], j) => (
                <rect key={j} x={x(a) - w / 2} y={y(b)} width={w} height={Math.max(0, H - pad - y(b))} fill={color} rx={1} />
              ))}
            </g>
          );
        }
        if (l.mode === "markers") {
          return (
            <g key={i}>
              {l.pts.map(([a, b], j) => (
                <circle key={j} cx={x(a)} cy={y(b)} r={2.2} fill={color} opacity={0.75} />
              ))}
            </g>
          );
        }
        const d = l.pts.map(([a, b], j) => `${j ? "L" : "M"}${x(a).toFixed(1)},${y(b).toFixed(1)}`).join("");
        const area = `${d}L${x(l.pts[l.pts.length - 1][0]).toFixed(1)},${H}L${x(l.pts[0][0]).toFixed(1)},${H}Z`;
        return (
          <g key={i}>
            {i === 0 && <path d={area} fill={color} opacity={0.07} />}
            <path d={d} fill="none" stroke={color} strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
          </g>
        );
      })}
    </svg>
  );
}

export function Spark({ values, width = 96, height = 24 }: { values: number[]; width?: number; height?: number }) {
  if (!values?.length) return null;
  const d = values.map((v, i) => `${i ? "L" : "M"}${((i / (values.length - 1)) * width).toFixed(1)},${(height - 2 - v * (height - 4)).toFixed(1)}`).join("");
  return (
    <svg width={width} height={height} className="block" aria-hidden>
      <path d={d} fill="none" stroke="var(--s1)" strokeWidth={1.5} strokeLinejoin="round" />
    </svg>
  );
}
