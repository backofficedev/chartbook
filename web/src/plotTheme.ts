import { own } from "./own.ts";
import { decodeReferences } from "./search.ts";

export type PlotFigure = { data: any[]; layout: any; frames?: any[] };

export type PlotPalette = {
  ink: string;
  ink2: string;
  ink3: string;
  line: string;
  lineStrong: string;
  surface: string;
  series: string[];
  shades?: [string, string];
};

/** A colour's red, green and blue: of `#rgb`, `#rrggbb`, `rgb(…)`, black and white. Null for one spelled otherwise. */
function rgb(color: string): number[] | null {
  const text = own({ black: "#000", white: "#fff" }, color.trim().toLowerCase()) ?? color.trim();
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(text)?.[1];
  if (hex) {
    const n = parseInt(hex.length === 3 ? hex.replace(/./g, "$&$&") : hex, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  const parts = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)\s*(?:[,/]\s*[\d.]+%?\s*)?\)$/i.exec(text);
  return parts ? parts.slice(1, 4).map(Number) : null;
}

function alpha(color: string, a: number): string | undefined {
  const c = rgb(color);
  return c ? `rgba(${c.join(",")},${a})` : undefined; // undefined: Plotly's own, half as strong as the line
}

function luminance(c: number[]): number {
  const [r, g, b] = c.map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/**
 * Whether a colour is a black, white or grey that this page's ground hides: a black line in dark mode. A pale blue is
 * none, which its author chose; nor is a colour that lets the page through, which was not meant to be seen.
 */
function hidden(color: string, surface: string): boolean {
  const [c, ground] = [rgb(color), rgb(surface)];
  const through = /[,/]\s*([\d.]+)(%?)\s*\)$/.exec(/^rgba|\//i.test(color.trim()) ? color.trim() : "");
  if (!c || !ground || (through && Number(through[1]) < (through[2] ? 100 : 1)) || Math.max(...c) - Math.min(...c) > 4) return false;
  const [low, high] = [luminance(c), luminance(ground)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05) < 1.35;
}

/** Whether two colours could be taken for one another. */
const alike = (a: number[], b: number[]) => a.every((v, i) => Math.abs(v - b[i]) < 40);

/** The colours plotly.py gives the series of a figure whose author chose none, in its order. */
const PLOTLY_COLORS = ["#636efa", "#ef553b", "#00cc96", "#ab63fa", "#ffa15a", "#19d3f3", "#ff6692", "#b6e880", "#ff97ff", "#fecb52"];

const oneColor = (value: unknown): string | undefined => (typeof value === "string" && value ? value : undefined);

/** How tall a notebook's figure is drawn: as its author set it (a figure of several panels is squashed in less), within reason (a frame may be as tall); else 380. */
export function figureHeight(fig: any): number {
  const own = fig?.layout?.height;
  return typeof own === "number" && Number.isFinite(own) ? Math.min(Math.max(own, 100), 4000) : 380;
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

/** A scatter's mode, as text whatever the file has there. */
const modeOf = (t: any): string => (typeof t.mode === "string" ? t.mode : "lines");
const LINES = ["scatter", "scattergl"];
/** The kinds of trace that take the next colour of a figure's series, in one line or one marker colour. */
const COLORED = [...LINES, "bar", "histogram", "box", "violin"];

/** A trace's own colour, the one its legend entry has; undefined where it has none, or one for each point. */
function ownColor(t: any): string | undefined {
  const [line, marker] = [oneColor(t.line?.color), oneColor(t.marker?.color)];
  return LINES.includes(t.type ?? "scatter") && modeOf(t).includes("lines") ? line ?? marker : marker ?? line;
}

/** A copy that shares no list and no table with what it was made from: Plotly writes into both, and empties some. */
export function apart<T>(value: T): T {
  if (Array.isArray(value)) return (value.some((one) => typeof one === "object" && one !== null) ? value.map(apart) : value.slice()) as T;
  if (!value || Object.prototype.toString.call(value) !== "[object Object]") return value;
  return Object.fromEntries(Object.entries(value).map(([key, one]) => [key, apart(one)])) as T;
}

/**
 * A chart as it stands on the page, in the colours of another palette: wherever the two drawings of it, one in each
 * (*here* and *there*), say two things, what *there* says; all else, a zoom or a hidden line, as it is *now*.
 */
export function relit(now: any, here: any, there: any): any {
  const table = (v: any) => typeof v === "object" && v !== null;
  if (!table(here) || !table(there)) return here === there || there === undefined ? now : there;
  if (!table(now) || Array.isArray(now) !== Array.isArray(here) || Array.isArray(here) !== Array.isArray(there)) return now;
  if (!Array.isArray(now)) return Object.fromEntries(Object.keys(now).map((k) => [k, relit(own(now, k), own(here, k), own(there, k))]));
  if (!now.some(table)) return here.length === there.length && here.every((v: any, i: number) => v === there[i]) ? now : there;
  // Of bands, those in view stand there alone: each is matched by its name in the legend
  return now.map((one, i) => {
    const group = one?.legendgroup;
    const at = one?.type === "rect" && group !== undefined ? here.findIndex((h: any) => h?.legendgroup === group) : i;
    return at < 0 ? one : relit(one, here.at(at), there.at(at));
  });
}

/** A picture of it, to be read on any page: the light drawing on white. */
export function pictureOf(now: PlotFigure, here: PlotFigure, light: PlotFigure): PlotFigure {
  const { data, layout } = apart(relit({ data: now.data, layout: now.layout }, here, light));
  return { data, layout: { ...layout, paper_bgcolor: "#ffffff", plot_bgcolor: "#ffffff" } };
}

/**
 * The author's figure, in the site's type and grid. The data are untouched, and the figure given stays as it is
 * whatever Plotly does to this one.
 *
 * A colour that says which group a trace is of, or that its author chose, still says so:
 * plotly.py's own colours become the site's one for one, so that a group has one colour in
 * every panel and in the legend, and any other colour stays. A figure with more groups than
 * the site has hues keeps its own.
 */
export function themeFigure(fig: PlotFigure, compact: boolean, palette: PlotPalette): PlotFigure {
  const { ink, ink2, ink3, line, lineStrong, surface, series } = palette;
  // The colours of a chart ChartBook drew (chartbook.textcharts) are this site's, in the light: taken anew, for the dark too
  const text = fig.layout?.meta?.chartbook === "text";
  // The dots on a line's lone points, which stand last among its traces, are in that line's colour
  const dots: any[] = text ? fig.data.filter((t) => t?.meta?.dots_of !== undefined) : [];
  if (text) fig = { ...fig, data: fig.data.filter((t) => !dots.includes(t)).map((t) => (t.type === "bar" ? { ...t, marker: { ...t.marker, color: undefined } } : { ...t, line: { ...t.line, color: undefined } })) };
  const template = fig.layout?.template;
  const given = fig.layout?.colorway ?? template?.layout?.colorway;
  const colorway: string[] | null =
    Array.isArray(given) && given.length && given.every((c) => typeof c === "string") && given.some((c, i) => c.toLowerCase() !== PLOTLY_COLORS[i]) ? given : null;

  const drawn = (t: any) => COLORED.includes(t.type ?? "scatter");
  const framed: any[] = (Array.isArray(fig.frames) ? fig.frames : []).flatMap((f) => (Array.isArray(f?.data) ? f.data : [])).filter((t) => t && typeof t === "object");
  const groups = [...new Set([...fig.data, ...framed].filter(drawn).map((t) => ownColor(t)?.toLowerCase()))].filter((c) => c && PLOTLY_COLORS.includes(c)) as string[];
  const bare = fig.data.filter((t) => drawn(t) && !ownColor(t) && !byPoint(t.marker?.color)).length;
  const ours = groups.length + bare <= series.length;
  /**
   * An author's colour as this page can show it: one that the ground hides becomes a tone of the page's text, one
   * that no other colour of the figure is like, so that two series do not become one. Where none is left it stays.
   */
  const used = [...fig.data, ...framed]
    .flatMap((t) => [oneColor(t.line?.color), oneColor(t.marker?.color)])
    .filter((c): c is string => c !== undefined && !hidden(c, surface))
    .flatMap((c) => [rgb(c) ?? []].filter((v) => v.length));
  const shownAs = new Map<string, string>();
  const visible = (color: string): string => {
    if (!hidden(color, surface)) return color;
    const key = String(rgb(color));
    if (!shownAs.has(key)) {
      const tone = [ink, ink3, ink2].find((t) => !used.some((c) => alike(c, rgb(t) ?? c)));
      shownAs.set(key, tone ?? color);
      if (tone) used.push(rgb(tone)!);
    }
    return shownAs.get(key)!;
  };
  /** The site's colour for one of the figure's. */
  const hue = (color: string) => {
    const slot = ours ? groups.indexOf(color.toLowerCase()) : -1;
    return slot < 0 ? visible(color) : series[slot];
  };
  let next = 0;
  /** The colour of a trace that names none: the next one, as Plotly gives them. */
  const nextHue = () => {
    const i = next++;
    if (colorway) return visible(colorway[i % colorway.length]);
    return ours ? series[groups.length + i] : PLOTLY_COLORS[(groups.length + i) % PLOTLY_COLORS.length];
  };

  // plotly.py 5 gives each trace of a stacked figure an offsetgroup of its own, by which this plotly.js sets them side by side
  const stacked = ["relative", "stack"].includes(fig.layout?.barmode);
  const copied = (t: any) => {
    const out = { ...t };
    if (stacked && t.alignmentgroup === "True") {
      delete out.offsetgroup;
      delete out.alignmentgroup;
    }
    return out;
  };
  /** An outline that the author drew: a white bar or dot in it is seen as it is. */
  const outlined = (t: any) => Boolean(t.marker?.line && t.marker.line.width !== 0 && (t.marker.line.color || t.marker.line.width));
  const outline = (t: any) => (oneColor(t.marker.line.color) ? { ...t.marker.line, color: visible(t.marker.line.color) } : t.marker.line);
  /** The one colour of a bar or a dot. */
  const filled = (t: any, color: string) => (outlined(t) && !PLOTLY_COLORS.includes(color.toLowerCase()) ? color : hue(color));
  const data = fig.data.map((t) => {
    const out = copied(t);
    const type = t.type ?? "scatter";
    if (type === "bar") {
      const own = ownColor(t);
      out.marker = { ...t.marker, color: byPoint(t.marker?.color) ? t.marker.color : own ? filled(t, own) : nextHue(), line: outlined(t) ? outline(t) : { width: 0 } };
      out.opacity = t.opacity ?? (text ? 1 : 0.85); // the paper's own colours
    } else if (COLORED.includes(type) && !LINES.includes(type)) {
      const own = ownColor(t);
      const c = own ? hue(own) : byPoint(t.marker?.color) ? undefined : nextHue();
      if (c) out.marker = { ...t.marker, color: c };
      if (oneColor(t.line?.color)) out.line = { ...t.line, color: hue(t.line.color) };
    } else if (LINES.includes(type)) {
      const mode = modeOf(t);
      const own = ownColor(t);
      const c = own ? hue(own) : byPoint(t.marker?.color) && !mode.includes("lines") ? series[0] : nextHue();
      // A width the author gave stays: 0 is the edge of a band, which is not drawn
      if (mode.includes("lines")) out.line = { ...t.line, color: c, width: t.line?.width ?? (compact ? 1.5 : 2) };
      if (mode.includes("markers")) {
        const size = t.marker?.size ?? 7;
        const dot = oneColor(t.marker?.color);
        const color = byPoint(t.marker?.color) ? t.marker.color : dot ? filled(t, dot) : c;
        // The page's colour round a dot parts it from its neighbours; round a small one it would cover it
        const edge = byPoint(size) ? 0.5 : Number(size) < 5 ? 0 : 1;
        out.marker = { ...t.marker, color, size, line: outlined(t) ? outline(t) : { color: surface, width: edge } };
      }
      if (t.fill && t.fill !== "none") out.fillcolor = t.fillcolor ?? alpha(c, 0.12);
    } else if (!t.colorscale && !t.coloraxis && own<any>(template?.data, type)?.[0]?.colorscale) {
      out.colorscale = own<any>(template.data, type)[0].colorscale; // the template goes, and a heatmap's colours are its
    }
    out.hoverlabel = { ...t.hoverlabel, bordercolor: lineStrong };
    return out;
  });

  for (const t of dots) {
    const color = data.find((one) => one.meta?.series === t.meta.dots_of)?.line?.color;
    data.push({ ...t, marker: { ...t.marker, color, line: { color: surface, width: 0.5 } } });
  }

  // A frame changes what it names and nothing else, so only a colour it gives is translated
  const frames = Array.isArray(fig.frames) && fig.frames.length
    ? fig.frames.map((f) => ({
        ...f,
        ...(f?.layout && { layout: { ...f.layout, title: undefined } }),
        ...(Array.isArray(f?.data) && {
          data: f.data.map((t: any) => {
            if (!t || typeof t !== "object" || !drawn(t)) return t;
            const out = copied(t);
            if (oneColor(t.line?.color)) out.line = { ...t.line, color: hue(t.line.color) };
            if (oneColor(t.marker?.color)) out.marker = { ...t.marker, color: filled(t, t.marker.color) };
            if (outlined(t)) out.marker = { ...out.marker, line: outline(t) };
            return out;
          }),
        }),
      }))
    : undefined;

  const axis = (a: any = {}, isX: boolean) => ({
    ...a,
    title:
      typeof a.title === "string"
        ? { text: a.title, font: { size: 12, color: ink3 }, standoff: 8 }
        : a.title
          ? { ...a.title, font: { size: 12, color: ink3 }, standoff: 8 }
          : a.title,
    gridcolor: isX ? "rgba(0,0,0,0)" : line,
    zerolinecolor: text ? ink3 : lineStrong,
    linecolor: isX ? lineStrong : "rgba(0,0,0,0)",
    tickcolor: lineStrong,
    tickfont: { size: 11.5, color: ink3 },
    showline: isX,
    ticks: isX ? "outside" : "",
    ticklen: 4,
    automargin: true,
    showspikes: isX && !(text && fig.layout?.hovermode === "closest"), // over bars its edge, of the page's colour, cuts one in two
    spikemode: "across",
    spikethickness: 1,
    spikecolor: lineStrong,
    spikedash: "solid",
  });

  const layout: any = { ...fig.layout };
  layout.colorway = colorway ?? (ours ? series : PLOTLY_COLORS);
  layout.colorscale = layout.colorscale ?? template?.layout?.colorscale;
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
  layout.hoverlabel = { namelength: -1, bgcolor: surface, bordercolor: lineStrong, font: { family: "Inter Variable, ui-sans-serif", size: 12, color: ink } };
  layout.legend = { orientation: "h", x: 0, xanchor: "left", y: 1.02, yanchor: "bottom", bgcolor: "rgba(0,0,0,0)", font: { size: 12, color: ink2 }, itemclick: "toggle" };
  // As Plotly decides: the author's word, or more than one entry; a pie's slices are named nowhere else
  layout.showlegend =
    fig.layout?.showlegend ?? (data.filter((t) => t.showlegend !== false).length > 1 || data.some((t) => t.showlegend === true || (t.type === "pie" && t.showlegend !== false)));
  // The unit of an axis stands over it, where a legend would else make the room
  if (text && !layout.showlegend && fig.layout?.annotations?.length) layout.margin.t = 28;
  const [shade0, shade1] = palette.shades ?? [ink3, "#d4a373"];
  layout.shapes = (fig.layout?.shapes ?? []).map((s: any) =>
    text && s.type === "rect"
      ? { ...s, fillcolor: s.meta?.shade === 1 ? shade1 : shade0, opacity: s.meta?.shade === 1 ? 0.22 : 0.20, line: { width: 1, color: s.meta?.shade === 1 ? shade1 : shade0 } } // an edge, or two months of forty years are none on a phone
      : text
        ? { ...s, line: { ...s.line, color: s.y1 === 0 ? ink3 : line } }
        : s.type === "rect" && !s.fillcolor && !oneColor(s.line?.color)
          ? { ...s, fillcolor: ink3, opacity: 0.09, line: { width: 0 } } // recession shading and the like
          : s.fillcolor || oneColor(s.line?.color)
            ? { ...s, line: { ...s.line, ...(oneColor(s.line?.color) ? { color: visible(s.line.color) } : { width: 0 }) } } // a colour its author chose
            : { ...s, line: { ...s.line, color: ink3, width: s.line?.width ?? 1, dash: s.line?.dash ?? "dot" } },
  );
  layout.annotations = (fig.layout?.annotations ?? []).map((a: any) => text ? { ...a, font: { size: 11.5, color: ink3 } } : ({ ...a, font: { ...a.font, size: a.font?.size ?? 11, color: oneColor(a.font?.color) ? visible(a.font.color) : ink3 }, bgcolor: "rgba(0,0,0,0)" }));
  return apart(frames ? { data, layout, frames } : { data, layout });
}
