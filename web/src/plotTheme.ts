import { decodeReferences } from "./search.ts";

export type PlotFigure = { data: any[]; layout: any };

export type PlotPalette = {
  ink: string;
  ink2: string;
  ink3: string;
  line: string;
  lineStrong: string;
  surface: string;
  series: string[];
};

function alpha(hex: string, a: number) {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

/** A figure's own title as words, for a page that has no other name for it: Plotly's `<b>` and `<br>` are not text. */
export function plainTitle(title: unknown): string {
  const text = typeof title === "string" ? title : (title as { text?: unknown } | null | undefined)?.text;
  if (typeof text !== "string") return "";
  const words = text.replace(/<br\s*\/?>/gi, " ").replace(/<\/?[a-z][^<>]*>/gi, "").replace(/\s+/g, " ").trim();
  return decodeReferences(words);
}

/**
 * Whether a marker's size or colour is one value a point, which is data: a list,
 * or a list as plotly.py 6 and later write it, `{"bdata": …, "dtype": …}`.
 */
const byPoint = (value: unknown) => Array.isArray(value) || (typeof value === "object" && value !== null && "bdata" in value);

/** The author's figure, in the site's type, grid and hues. The data are untouched. */
export function themeFigure(fig: PlotFigure, compact: boolean, palette: PlotPalette): PlotFigure {
  const { ink, ink2, ink3, line, lineStrong, surface, series } = palette;

  // plotly.py 5 gives each trace of a stacked figure an offsetgroup of its own, by which this plotly.js sets them side by side
  const stacked = ["relative", "stack"].includes(fig.layout?.barmode);
  let slot = 0;
  const data = fig.data.map((t) => {
    const c = series[slot++ % series.length];
    const out = { ...t };
    if (stacked && t.alignmentgroup === "True") {
      delete out.offsetgroup;
      delete out.alignmentgroup;
    }
    const type = t.type ?? "scatter";
    if (type === "bar") {
      out.marker = { ...t.marker, color: byPoint(t.marker?.color) ? t.marker.color : c, line: { width: 0 } };
      out.opacity = 0.85;
    } else if (type === "scatter" || type === "scattergl") {
      const mode = t.mode ?? "lines";
      if (mode.includes("lines")) out.line = { ...t.line, color: c, width: compact ? 1.5 : 2 };
      if (mode.includes("markers")) {
        const size = byPoint(t.marker?.size) ? t.marker.size : Math.max(Number(t.marker?.size) || 0, 7);
        const color = byPoint(t.marker?.color) ? t.marker.color : c;
        out.marker = { ...t.marker, color, size, line: { color: surface, width: 1 } };
      }
      if (t.fill && t.fill !== "none") out.fillcolor = alpha(c, 0.12);
    }
    out.hoverlabel = { ...t.hoverlabel, bordercolor: lineStrong };
    return out;
  });

  const axis = (a: any = {}, isX: boolean) => ({
    ...a,
    title:
      typeof a.title === "string"
        ? { text: a.title, font: { size: 12, color: ink3 }, standoff: 8 }
        : a.title
          ? { ...a.title, font: { size: 12, color: ink3 }, standoff: 8 }
          : a.title,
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
  layout.modebar = { bgcolor: "rgba(0,0,0,0)", color: ink3, activecolor: ink };
  layout.font = { family: "Inter Variable, ui-sans-serif, system-ui", size: 12, color: ink2 };
  layout.margin = { l: 8, r: 8, t: 8, b: 8, pad: 0 };
  const nonCartesian = new Set(["heatmap", "pie", "choropleth", "scattergeo", "surface", "contour", "treemap", "sunburst"]);
  const verticalCartesian =
    fig.data.length > 0 &&
    fig.data.every((t) => !nonCartesian.has(t.type ?? "scatter") && t.orientation !== "h");
  if (!layout.hovermode && verticalCartesian) {
    layout.hovermode = "x unified";
  }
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
