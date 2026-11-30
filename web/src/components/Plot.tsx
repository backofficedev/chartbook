import { Download, Maximize2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { loadData, loadPlotly } from "../data";
import { token, useTheme } from "../theme";
import { cx } from "./ui";

type Figure = { data: any[]; layout: any };

const RANGES = [
  { id: "1Y", years: 1 },
  { id: "5Y", years: 5 },
  { id: "10Y", years: 10 },
  { id: "All", years: 0 },
] as const;

function isDateAxis(fig: Figure) {
  if (fig.layout?.xaxis?.type === "date") return true;
  const x = fig.data?.[0]?.x;
  const first = Array.isArray(x) ? x[0] : null;
  return typeof first === "string" && /^\d{4}-\d{2}-\d{2}/.test(first);
}

function lastX(fig: Figure): Date | null {
  let best: number | null = null;
  for (const t of fig.data) {
    if (!Array.isArray(t.x) || !t.x.length) continue;
    const v = Date.parse(t.x[t.x.length - 1]);
    if (!isNaN(v) && (best == null || v > best)) best = v;
  }
  return best == null ? null : new Date(best);
}

function alpha(hex: string, a: number) {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

/** The author's figure, in the site's type, grid and hues. The data are untouched. */
function themed(fig: Figure, compact: boolean): Figure {
  const ink = token("ink");
  const ink2 = token("ink-2");
  const ink3 = token("ink-3");
  const line = token("line");
  const lineStrong = token("line-strong");
  const surface = token("surface");
  const series = Array.from({ length: 8 }, (_, i) => token(`s${i + 1}`));

  let slot = 0;
  const data = fig.data.map((t) => {
    const c = series[slot++ % 8];
    const out = { ...t };
    const type = t.type ?? "scatter";
    if (type === "bar") {
      out.marker = { ...t.marker, color: c, line: { width: 0 } };
      out.opacity = 0.85;
    } else if (type === "scatter" || type === "scattergl") {
      const mode = t.mode ?? "lines";
      if (mode.includes("lines")) out.line = { ...t.line, color: c, width: compact ? 1.5 : 2 };
      if (mode.includes("markers")) out.marker = { ...t.marker, color: c, size: Math.max(t.marker?.size ?? 0, 7), line: { color: surface, width: 1 } };
      if (t.fill && t.fill !== "none") out.fillcolor = alpha(c, 0.12);
    }
    out.hoverlabel = { ...t.hoverlabel, bordercolor: lineStrong };
    return out;
  });

  const axis = (a: any = {}, isX: boolean) => ({
    ...a,
    title: a.title ? { ...a.title, font: { size: 12, color: ink3 }, standoff: 8 } : a.title,
    gridcolor: isX ? "rgba(0,0,0,0)" : line,
    zerolinecolor: lineStrong,
    linecolor: isX ? lineStrong : "rgba(0,0,0,0)",
    tickcolor: lineStrong,
    tickfont: { size: 11.5, color: ink3 },
    showline: isX,
    ticks: isX ? "outside" : "",
    ticklen: 4,
    automargin: true,
    showspikes: isX,
    spikemode: "across",
    spikethickness: 1,
    spikecolor: lineStrong,
    spikedash: "solid",
  });

  const layout: any = { ...fig.layout };
  for (const k of Object.keys(layout)) {
    if (/^xaxis\d*$/.test(k)) layout[k] = axis(layout[k], true);
    if (/^yaxis\d*$/.test(k)) layout[k] = axis(layout[k], false);
  }
  layout.xaxis = axis(fig.layout?.xaxis, true);
  // an x of plain years (2020, 2021, …) reads as years: no "2,020.5" between them
  const xs = fig.data.flatMap((t) => (Array.isArray(t.x) ? t.x : []));
  if (xs.length && !layout.xaxis.tickformat && xs.every((v) => Number.isInteger(v) && v >= 1800 && v <= 2200)) {
    layout.xaxis.tickformat = "d";
    if (Math.max(...xs) - Math.min(...xs) <= 12) layout.xaxis.dtick = 1;
  }
  layout.yaxis = axis(fig.layout?.yaxis, false);
  delete layout.template;
  delete layout.width;
  delete layout.height;
  layout.title = undefined; // the page carries the title
  layout.autosize = true;
  layout.paper_bgcolor = "rgba(0,0,0,0)";
  layout.plot_bgcolor = "rgba(0,0,0,0)";
  layout.font = { family: "Inter Variable, ui-sans-serif, system-ui", size: 12, color: ink2 };
  layout.margin = { l: 8, r: 8, t: 8, b: 8, pad: 0 };
  layout.hovermode = "x unified";
  layout.hoverlabel = { bgcolor: surface, bordercolor: lineStrong, font: { family: "Inter Variable, ui-sans-serif", size: 12, color: ink } };
  layout.legend = { orientation: "h", x: 0, xanchor: "left", y: 1.02, yanchor: "bottom", bgcolor: "rgba(0,0,0,0)", font: { size: 12, color: ink2 }, itemclick: "toggle" };
  layout.showlegend = data.filter((t) => t.showlegend !== false).length > 1;
  layout.shapes = (fig.layout?.shapes ?? []).map((s: any) =>
    s.type === "rect"
      ? { ...s, fillcolor: ink3, opacity: 0.09, line: { width: 0 } } // recession shading and the like
      : { ...s, line: { ...s.line, color: ink3, width: 1, dash: "dot" } },
  );
  layout.annotations = (fig.layout?.annotations ?? []).map((a: any) => ({ ...a, font: { ...a.font, size: 11, color: ink3 }, bgcolor: "rgba(0,0,0,0)" }));
  return { data, layout };
}

export function Plot({ chartKey, figure: given, height = 460, compact = false, toolbar = true }: { chartKey?: string; figure?: Figure; height?: number; compact?: boolean; toolbar?: boolean }) {
  const el = useRef<HTMLDivElement>(null);
  const [fig, setFig] = useState<Figure | null>(given ?? null);
  const [err, setErr] = useState<string | null>(null);
  const [range, setRange] = useState<string>("All");
  const theme = useTheme();

  useEffect(() => {
    if (given || !chartKey) return;
    let live = true;
    loadData<Figure>("chart", chartKey).then((f) => live && setFig(f), (e) => setErr(String(e)));
    return () => {
      live = false;
    };
  }, [chartKey, given]);

  const dated = useMemo(() => (fig ? isDateAxis(fig) : false), [fig]);

  useEffect(() => {
    if (!fig || !el.current) return;
    let live = true;
    const node = el.current;
    loadPlotly().then((Plotly) => {
      if (!live) return;
      const t = themed(fig, compact);
      Plotly.react(node, t.data, t.layout, { displaylogo: false, responsive: true, displayModeBar: "hover", modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"] });
    });
    return () => {
      live = false;
    };
  }, [fig, theme, compact]);

  useEffect(() => () => void (el.current && window.Plotly?.purge(el.current)), []);

  function pick(id: string, years: number) {
    setRange(id);
    if (!fig || !el.current || !window.Plotly) return;
    if (!years) return window.Plotly.relayout(el.current, { "xaxis.autorange": true, "yaxis.autorange": true });
    const end = lastX(fig) ?? new Date();
    const start = new Date(end);
    start.setFullYear(end.getFullYear() - years);
    window.Plotly.relayout(el.current, { "xaxis.range": [start.toISOString(), end.toISOString()], "yaxis.autorange": true });
  }

  return (
    <div>
      {toolbar && (
        <div className="mb-3 flex items-center justify-between gap-3">
          <div className="flex gap-0.5 rounded-lg bg-surface-2 p-0.5">
            {dated &&
              RANGES.map((r) => (
                <button
                  key={r.id}
                  onClick={() => pick(r.id, r.years)}
                  className={cx(
                    "tnum rounded-md px-2.5 py-1 text-[12px] font-medium transition",
                    range === r.id ? "bg-surface text-ink shadow-card" : "text-ink-3 hover:text-ink",
                  )}
                >
                  {r.id}
                </button>
              ))}
          </div>
          <div className="flex items-center gap-1">
            <button
              title="Download PNG"
              onClick={() => window.Plotly?.downloadImage(el.current, { format: "png", scale: 2, filename: chartKey ?? "chart" })}
              className="rounded-md p-1.5 text-ink-3 hover:bg-surface-2 hover:text-ink"
            >
              <Download className="size-4" />
            </button>
            <button title="Full screen" onClick={() => el.current?.parentElement?.requestFullscreen?.()} className="rounded-md p-1.5 text-ink-3 hover:bg-surface-2 hover:text-ink">
              <Maximize2 className="size-4" />
            </button>
          </div>
        </div>
      )}
      <div className="relative bg-surface" style={{ height }}>
        {!fig && !err && <div className="absolute inset-0 animate-pulse rounded-lg bg-surface-2" />}
        {err && <div className="grid h-full place-items-center text-[13px] text-ink-3">{err}</div>}
        <div ref={el} className="h-full w-full" />
      </div>
    </div>
  );
}
