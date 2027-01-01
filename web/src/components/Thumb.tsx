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
  const isImage = Boolean(r.file && r.file_kind === "image");
  const isPreviewImage = Boolean(r.preview_file && r.preview_kind === "image");
  const framed = Boolean(r.file) && !r.too_large && !useNativePlot(r) && !isImage && r.file_kind !== "pdf";
  useEffect(() => {
    if (!framed || !box.current) return;
    const io = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { rootMargin: "300px 0px" });
    io.observe(box.current);
    return () => io.disconnect();
  }, [framed]);
  if (isImage) {
    return (
      <div className="overflow-hidden rounded-t-md bg-surface" style={{ height }}>
        <img src={r.file} alt="" loading="lazy" decoding="async" className="h-full w-full bg-white object-contain" />
      </div>
    );
  }
  if (!framed && isPreviewImage && !r.thumb?.length) {
    return (
      <div className="overflow-hidden rounded-t-md bg-surface" style={{ height }}>
        <img src={r.preview_file} alt="" loading="lazy" decoding="async" className="h-full w-full bg-white object-contain" />
      </div>
    );
  }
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
  const lines: { pts: [number, number][]; bar?: boolean; base?: number; mode?: string; beside?: [number, number] }[] = r.thumb ?? [];
  const W = 320;
  const H = height;
  const pad = 10;
  const barWidth = (n: number) => Math.max(1, ((W - pad * 2) / n) * 0.7);
  // Half a bar of room at each end, so that the first and last bars are drawn whole
  const inset = Math.max(0, ...lines.filter((l) => l.bar).map((l) => barWidth(l.pts.length) / 2));
  const x = (v: number) => pad + inset + v * (W - (pad + inset) * 2);
  const y = (v: number) => H - pad - v * (H - pad * 2);
  if (!lines.length) {
    // A PDF, or a chart with nothing small to draw, says so: an empty box would look like a chart that failed
    return (
      <div style={{ height }} className="grid place-items-center bg-surface-2 text-[12px] font-medium text-ink-3">
        {r.file_kind === "pdf" ? "PDF" : "No small picture"}
      </div>
    );
  }
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="block w-full" style={{ height }} aria-hidden>
      {[0.25, 0.5, 0.75].map((g) => (
        <line key={g} x1={0} x2={W} y1={y(g)} y2={y(g)} stroke="var(--line)" strokeWidth={1} vectorEffect="non-scaling-stroke" />
      ))}
      {lines.map((l, i) => {
        const color = `var(--s${(i % 8) + 1})`;
        if (l.bar) {
          const w = barWidth(l.pts.length);
          const zero = y(l.base ?? 0);
          // the bars of several series over one place stand side by side, as in the chart
          const [at, of] = l.beside ?? [0, 1];
          return (
            <g key={i} opacity={0.55}>
              {l.pts.map(([a, b], j) => (
                <rect key={j} x={x(a) - w / 2 + (w / of) * at} y={Math.min(y(b), zero)} width={w / of} height={Math.abs(zero - y(b))} fill={color} rx={1} />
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
        return (
          <path
            key={i}
            d={d}
            fill="none"
            stroke={color}
            strokeWidth={1.75}
            strokeLinejoin="round"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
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
