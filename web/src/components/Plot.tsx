import { Download, Maximize2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { loadData, loadPlotly } from "../data";
import { themeFigure, type PlotFigure as Figure } from "../plotTheme";
import { token, useTheme } from "../theme";
import { cx } from "./ui";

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

/** The range button that is lit as a chart opens: none where its author gave the axis a range. */
const opensAt = (fig: Figure) => (Array.isArray(fig.layout?.xaxis?.range) ? "" : "All");

function lastX(fig: Figure): Date | null {
  let best: number | null = null;
  for (const t of fig.data) {
    if (!Array.isArray(t.x) || !t.x.length) continue;
    const v = Date.parse(t.x[t.x.length - 1]);
    if (!isNaN(v) && (best == null || v > best)) best = v;
  }
  return best == null ? null : new Date(best);
}

function themed(fig: Figure, compact: boolean): Figure {
  return themeFigure(fig, compact, {
    ink: token("ink"),
    ink2: token("ink-2"),
    ink3: token("ink-3"),
    line: token("line"),
    lineStrong: token("line-strong"),
    surface: token("surface"),
    series: Array.from({ length: 8 }, (_, i) => token(`s${i + 1}`)),
  });
}

/** Its drawing scales with its box: Plotly sizes it in pixels, for the screen, and a printed page is narrower (index.css, print). */
function scalable(node: HTMLElement) {
  for (const svg of node.querySelectorAll("svg.main-svg")) {
    const [w, h] = [svg.getAttribute("width"), svg.getAttribute("height")].map(Number);
    if (w > 0 && h > 0) svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  }
}

export function Plot({ chartKey, figure: given, height = 460, compact = false, toolbar = true }: { chartKey?: string; figure?: Figure; height?: number; compact?: boolean; toolbar?: boolean }) {
  const el = useRef<HTMLDivElement>(null);
  const [fig, setFig] = useState<Figure | null>(given ?? null);
  const [err, setErr] = useState<string | null>(null);
  const [range, setRange] = useState<string>("All");
  const theme = useTheme();

  useEffect(() => {
    setErr(null);
    setRange("All");
    if (given) {
      setFig(given);
      setRange(opensAt(given));
      return;
    }
    if (!chartKey) {
      setFig(null);
      return;
    }
    let live = true;
    loadData<Figure>("chart", chartKey).then(
      (f) => {
        if (!live) return;
        setFig(f);
        setRange(opensAt(f));
      },
      (e) => live && setErr(String(e)),
    );
    return () => {
      live = false;
    };
  }, [chartKey, given]);

  const dated = useMemo(() => (fig ? isDateAxis(fig) : false), [fig]);

  useEffect(() => {
    if (!fig || !el.current) return;
    let live = true;
    const node = el.current;
    loadPlotly().then(async (Plotly) => {
      if (!live) return;
      const t = themed(fig, compact);
      // showSendToCloud: Plotly's own button would upload the chart, with its data, to Plotly's servers
      const config = { displaylogo: false, showSendToCloud: false, responsive: true, displayModeBar: window.matchMedia("(hover: none)").matches ? false : "hover", modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"] };
      await Plotly.react(node, { data: t.data, layout: t.layout, frames: t.frames, config });
      if (!live) return;
      scalable(node);
      (node as any).removeAllListeners?.("plotly_afterplot");
      (node as any).on?.("plotly_afterplot", () => scalable(node));
    }).catch((e) => {
      // Its file is its author's: one with a value no chart can have says so here, where it left an empty box
      console.error(e);
      if (live) setErr("This chart could not be drawn from its file.");
    });
    return () => {
      live = false;
    };
  }, [fig, theme, compact]);

  // The node, kept: React has emptied the ref by the time this runs, and Plotly was never told to let the chart go
  useEffect(() => {
    const node = el.current;
    return () => void (node && window.Plotly?.purge(node));
  }, []);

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
