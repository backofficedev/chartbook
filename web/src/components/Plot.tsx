import { Download, Maximize2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { keepApart } from "../../../src/chartbook/keep_apart.js";
import { addressOf, areDots, digitsSaid, findPoint, hasPoints, hiddenBands, shadeRelayout, upright, withAxes, withHidden, withPoint, withWordsUnderThePointer, type AxisRanges, type ChartPoint } from "../chartPoint";
import { lastYears, standsAt } from "../chartSpan";
import { loadData, loadPlotly } from "../data";
import { fmtNum } from "../claimValues";
import { onPrint, SHEET } from "../paper";
import { savePicture, type Words } from "../picture";
import { pictureOf, themeFigure, type PlotFigure as Figure } from "../plotTheme";
import { inTheLight, token, useTheme } from "../theme";
import { CopyButton, cx } from "./ui";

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

/** A chart of lines that ChartBook drew, with its axis from its first place to its last, as Plotly draws it: said, so that the dot on a chosen point, for which Plotly makes room, moves nothing. */
function withEnds(fig: Figure): Figure {
  const axis = fig.layout?.xaxis;
  if (!hasPoints(fig) || axis?.range || !["date", "linear"].includes(axis?.type) || fig.data.some((t) => t.type !== "scatter" || (String(t.mode).includes("markers") && !areDots(t)))) return fig;
  const ends = fig.data.flatMap((t) => [t.x[0], t.x.at(-1)]).sort((a, b) => (typeof a === "number" ? a - b : a < b ? -1 : 1));
  return ends.length && ends[0] !== ends.at(-1) ? { ...fig, layout: { ...fig.layout, xaxis: { ...axis, range: [ends[0], ends.at(-1)] } } } : fig;
}

/** Each vertical axis fitted to its data, the one on the right too, which a claim's own limits may have set. */
function fitted(fig: Figure): Record<string, unknown> {
  const { yaxis, yaxis2, meta } = fig.layout ?? {};
  const whole = hasPoints(fig) ? (meta.whole ?? { yaxis: yaxis?.range, yaxis2: yaxis2?.range, yticks: yaxis?.tickvals }) : {};
  const back = (axis: "yaxis" | "yaxis2", ends: unknown) => (Array.isArray(ends) ? upright(axis, ends as [number, number], axis === "yaxis" ? whole.yticks : undefined) : { [`${axis}.autorange`]: true });
  return { ...back("yaxis", whole.yaxis), ...(yaxis2 && back("yaxis2", whole.yaxis2)) };
}

/** The letters of a chart, as `themeFigure` has them. */
const FACES = '"Inter Variable", ui-sans-serif, system-ui';

/** How many pixels wide a text is in the letters of a chart. */
const wide = (() => {
  let on: CanvasRenderingContext2D | null = null;
  return (text: string, size: number): number => {
    on ??= document.createElement("canvas").getContext("2d")!;
    on.font = `${size}px ${FACES}`;
    return on.measureText(text).width;
  };
})();

/** How much of a chart's width stands beside its drawing, as far as its axes say: the numbers of each. What Plotly took for them is known once it is drawn. */
function besideOf(fig: Figure): number {
  const numbers = [fig.layout?.yaxis, fig.layout?.yaxis2].flatMap((axis) => {
    const { range, type } = axis ?? {};
    return Array.isArray(range) ? [Math.max(...range.map((one) => wide(fmtNum(type === "log" ? 10 ** Number(one) : Number(one)), 12)))] : [];
  });
  return numbers.reduce((all, one) => all + one + 6, 16);
}

type Over = { names: Map<number, string>; bands: Map<string, string>; units: Map<number, string>; under?: string; top: number; foot: number };

/** The words over a chart that ChartBook drew, of which none lies on another (src/chartbook/keep_apart.js), where its drawing is *room* wide: each in rows, and the room that they take. */
function wordsOver(fig: Figure, room: number, { shapes, showlegend } = fig.layout): Over {
  const text = (one: unknown) => String(one ?? "");
  const lines = showlegend ? fig.data.flatMap((t, i) => (areDots(t) || t.showlegend === false ? [] : [i])) : [];
  const bands: any[] = showlegend ? (shapes ?? []).filter((s: any) => s?.showlegend && s.visible !== false) : [];
  const said: any[] = fig.layout.annotations ?? [];
  const sides = ["yaxis", "yaxis2"].map((axis) => said.findIndex((one) => one?.name === `unit of ${axis}`));
  const { names, units, under, high } = keepApart(
    { names: [...lines.map((i) => text(fig.data[i].name)), ...bands.map((s) => text(s.name))], units: sides.map((i) => (i < 0 ? "" : text(said[i].text))), under: text(fig.layout.xaxis?.title?.text) },
    room, wide,
  );
  const rows = (all: string[]) => all.join("<br>");
  return {
    names: new Map(lines.map((i, at) => [i, rows(names[at])])),
    bands: new Map(bands.map((s, at) => [text(s.name), rows(names[lines.length + at])])),
    units: new Map(sides.flatMap((i, at) => (i < 0 ? [] : [[i, rows(units[at])] as [number, string]]))),
    ...(under.length && { under: rows(under) }),
    top: high.legend + (high.units ? high.units + (high.legend ? 11 : 13) : high.legend ? 4 : 8),
    foot: 16 * Math.max(0, under.length - 1),
  };
}

/** The words of a chart, with the room that they take at most: with all its bands too, of which a claim's limits leave some out. */
function wordsOf(fig: Figure, room: number): Over {
  const over = wordsOver(fig, room);
  const all = fig.layout?.meta?.whole;
  return all?.shapes ? { ...over, top: Math.max(over.top, wordsOver(fig, room, all).top) } : over;
}

/** The room over a drawing that a chart's usual height has in it: a legend of one row, and the unit under it. */
const USUAL = 56;

/** The names under bars where there is no room for them side by side: aslant, or upright where one of them would begin left of the chart; and the height that they take. */
function slantedNames(fig: Figure, room: number): { angle: number; high: number } | null {
  if (!hasPoints(fig) || fig.layout?.xaxis?.type !== "category") return null;
  const names = [...new Set(fig.data.flatMap((t) => (Array.isArray(t.x) ? t.x.map(String) : [])))].map((name) => wide(name, 11.5));
  const each = room / Math.max(names.length, 1);
  const long = Math.max(...names, 0);
  if (long <= each - 6) return null;
  const left = besideOf(fig) - 8;
  return names.some((one, i) => 0.77 * one > left + each * (i + 0.5)) ? { angle: -90, high: Math.round(long) } : { angle: -40, high: Math.round(0.64 * long) }; // the cosine and the sine of 40 degrees
}

/** What its words and the names under the axis take beyond a chart's usual height. */
function taller(fig: Figure, room: number): number {
  if (!hasPoints(fig)) return 0;
  const { top, foot } = wordsOf(fig, room);
  return Math.max(0, top - USUAL) + foot + (slantedNames(fig, room)?.high ?? 0);
}

/** The ranges that a drawn chart's axes have now, but for those that Plotly fits to the data. */
function viewOf(node: HTMLElement): Record<string, unknown> {
  const { xaxis, yaxis, yaxis2 } = (node as any)._fullLayout ?? {};
  const held = Object.entries({ xaxis, yaxis, yaxis2 }).filter(([, axis]) => axis?.range && !axis.autorange);
  return Object.fromEntries(held.map(([name, axis]) => [`${name}.range`, [...axis.range]]));
}

/** The full x-axis range of a chart, without running theme/shape relayout work. */
function wholeXEnds(fig: Figure): unknown[] | undefined {
  return withEnds({ ...fig, layout: { ...fig.layout, xaxis: { ...fig.layout?.xaxis, range: undefined } } }).layout?.xaxis?.range;
}

type Hidden = ReadonlySet<string>;

/** The shaded bands as this screen has them: a long name in rows, as a line's is, and those hidden that a click on the legend hid. */
function wrapShapes(fig: Figure, shapes: any[] | undefined, hidden: Hidden, room: number): any[] | undefined {
  if (!hasPoints(fig) || !Array.isArray(shapes)) return shapes;
  const { bands } = wordsOver(fig, room, { shapes, showlegend: true });
  return withHidden(shapes.map((s: any) => (s?.type === "rect" && s.showlegend && s.name ? { ...s, name: bands.get(String(s.name)) ?? s.name } : s)), hidden);
}

/** Restored or re-clipped shaded shapes + legend/margin state for a range button or replay after "All". */
function shapesFor(
  fig: Figure,
  compact: boolean,
  hidden: Hidden,
  room: number,
  xEnds?: [string | number, string | number],
  yEnds?: [number, number],
  useWholeTop = true,
): Record<string, unknown> {
  const patch = shadeRelayout(fig, xEnds, yEnds, useWholeTop);
  if (!patch) return {};
  const out = themed(
    { ...fig, layout: { ...fig.layout, shapes: patch.shapes, ...(typeof patch.showlegend === "boolean" ? { showlegend: patch.showlegend } : {}) } },
    compact,
  );
  return {
    shapes: wrapShapes(fig, out.layout.shapes, hidden, room),
    ...(typeof patch.showlegend === "boolean" ? { showlegend: patch.showlegend } : {}),
    // As when it opened, or with more where more is named: the drawing stays in its place
    "margin.t": Math.max(wordsOf(fig, room).top, wordsOver(fig, room, { shapes: patch.shapes, showlegend: patch.showlegend ?? fig.layout.showlegend }).top),
  };
}

/** What a chart is told to show the whole of itself. */
function whole(fig: Figure, compact: boolean, hidden: Hidden, room: number): Record<string, unknown> {
  const ends = wholeXEnds(fig);
  return { ...(ends ? { "xaxis.range": ends } : { "xaxis.autorange": true }), ...shapesFor(fig, compact, hidden, room), ...fitted(fig) };
}

function themed(fig: Figure, compact: boolean): Figure {
  return themeFigure(fig, compact, {
    ink: token("ink"),
    ink2: token("ink-2"),
    ink3: token("ink-3"),
    line: token("line"),
    lineStrong: token("line-strong"),
    surface: token("surface"),
    series: Array.from({ length: 8 }, (_, i) => token(`c${i + 1}`)),
    shades: [token("shade-1"), token("shade-2")],
  });
}

type How = { compact: boolean; marked: ChartPoint | null; hidden: Hidden };

/** The figure as Plotly is given it: in the page's colours, its legend and names as there is room for them beside a drawing *room* pixels wide, and a dot on the chosen point. */
function drawingOf(fig: Figure, { compact, marked, hidden }: How, room: number): Figure {
  const plain = themed(withWordsUnderThePointer(fig), compact);
  if (hasPoints(fig)) {
    const { names, units, under, top } = wordsOf(fig, room);
    const { layout } = plain;
    plain.data = plain.data.map((t, i) => ({ ...t, name: names.get(i) ?? t.name }));
    layout.shapes = wrapShapes(fig, layout.shapes, hidden, room);
    layout.annotations = layout.annotations.map((a: any, i: number) => (units.has(i) ? { ...a, text: units.get(i), align: a.xanchor } : a));
    if (under) layout.xaxis = { ...layout.xaxis, title: { ...layout.xaxis.title, text: under } };
    layout.margin = { ...layout.margin, t: top };
    // At the top of the chart, by pixels, and as high as it is: Plotly cuts one off at half of the chart
    layout.legend = { ...layout.legend, yref: "container", y: 1, yanchor: "top", maxheight: 10_000, traceorder: "normal" };
  }
  // Down to the left: as Plotly slants them, the last one leaves a band free at the right of the chart
  const slanted = slantedNames(fig, room);
  if (slanted) plain.layout.xaxis = { ...plain.layout.xaxis, tickangle: slanted.angle };
  return marked ? withPoint(plain, marked, token("surface")) : plain;
}

/** Its drawing scales with its box, and its box has the drawing's own shape: Plotly sizes both in pixels, for the screen, and a printed page is narrower (index.css, print). */
function scalable(node: HTMLElement) {
  for (const svg of node.querySelectorAll("svg.main-svg")) {
    const [w, h] = [svg.getAttribute("width"), svg.getAttribute("height")].map(Number);
    if (!(w > 0 && h > 0)) continue;
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    node.style.setProperty("--drawn", `${w} / ${h}`);
    node.style.setProperty("--drawn-width", `${w}px`);
  }
}

/**
 * Draws a chart for paper into *sheet*, at once: a browser that prints waits for nothing. Nothing is left there where
 * Plotly could not draw it at once, and the drawing on the screen is printed then, scaled.
 */
function drawOnPaper(sheet: HTMLElement, picture: Figure, height: number) {
  const box = document.createElement("div");
  Object.assign(box.style, { width: `${SHEET}px`, height: `${height}px` });
  sheet.replaceChildren(box);
  try {
    void Promise.resolve(window.Plotly.newPlot(box, picture.data, { ...picture.layout, autosize: false, width: SHEET, height }, { staticPlot: true, responsive: false })).catch(console.error);
    scalable(box);
  } catch (e) {
    console.error(e);
  }
  if (!box.querySelector(".main-svg")?.hasAttribute("viewBox")) clearPaper(sheet);
}

function clearPaper(sheet: HTMLElement | null) {
  for (const box of sheet?.children ?? []) window.Plotly?.purge(box);
  sheet?.replaceChildren();
}

/** How long Plotly takes a second click for the other half of a double one, in milliseconds, and a little more. */
const SECOND_CLICK = 320;

/** Of the points under the pointer, one for each line where the hover is unified, the one that was clicked: the nearest up or down. */
function clicked(event: any, node: HTMLElement): { curveNumber: number; pointIndex: number } | undefined {
  const at = (event.event?.clientY ?? 0) - node.getBoundingClientRect().top;
  const away = (p: any) => Math.abs((p.yaxis?._offset ?? 0) + (p.yaxis?.d2p?.(p.y) ?? 0) - at);
  return [...(event.points ?? [])].sort((a, b) => away(a) - away(b))[0];
}

/**
 * @param point the address of a point (`dgs10/2026-12-31`), which is marked
 * @param onPoint told the address of a point that is clicked
 * @param words its title, note and sources, which the picture that is downloaded has with it
 * @param axes where its axes begin and end, where a claim shows it with limits of its own
 * @param address the chart's own (`cb:chart/yields`), by which the marked point is cited
 */
export function Plot({
  chartKey, figure: given, height = 460, compact = false, toolbar = true, point, onPoint, address, axes, words,
}: {
  chartKey?: string; figure?: Figure; height?: number; compact?: boolean; toolbar?: boolean; point?: string; onPoint?: (address: string) => void; address?: string; axes?: AxisRanges; words?: Words;
}) {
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
      (whole) => {
        if (!live) return;
        const f = withAxes(whole, axes);
        setFig(withEnds(f));
        setRange(opensAt(f));
      },
      (e) => live && setErr(String(e)),
    );
    return () => {
      live = false;
    };
    // `axes` is a part of the record, which does not change while its page is open
  }, [chartKey, given, axes]);

  const dated = useMemo(() => (fig ? isDateAxis(fig) : false), [fig]);
  const marked = useMemo(() => (fig && point ? findPoint(fig, point) : null), [fig, point]);
  /** The value of the marked point as the pointer says it, and whole for who rests there. */
  const value = useMemo(() => {
    const digits = marked ? digitsSaid(fig?.data.at(marked.trace)) : undefined;
    return marked && { said: fmtNum(digits ? Number(marked.y.toPrecision(digits)) : marked.y, true), whole: fmtNum(marked.y, true) };
  }, [fig, marked]);
  /** The chart's width, and how much of it Plotly has for what stands beside the drawing; 0 until each is known. */
  const [width, setWidth] = useState(0);
  const [beside, setBeside] = useState(0);
  const [, setLettered] = useState(false);
  useEffect(() => {
    // Measured in letters that are there: before, they would be as wide as another face's
    document.fonts?.load(`12px ${FACES}`).then(() => setLettered(true), () => {});
    const node = el.current!;
    let waits = 0;
    const measure = () => node.clientWidth && setWidth(node.clientWidth); // nothing while it is hidden, as on paper
    measure();
    const watch = new ResizeObserver(() => {
      window.clearTimeout(waits);
      waits = window.setTimeout(measure, 120);
    });
    watch.observe(node);
    return () => {
      window.clearTimeout(waits);
      watch.disconnect();
    };
  }, []);
  const room = (width || Math.min(window.innerWidth - 80, 900)) - (beside || (fig ? besideOf(fig) : 0));
  /** What the words over it are at this width, by which it is drawn again where they are others. */
  const laid = fig && hasPoints(fig) ? JSON.stringify([taller(fig, room), ...Object.values(wordsOf(fig, room)).map((one) => (one instanceof Map ? [...one] : one))]) : "";
  const told = useRef(onPoint);
  told.current = onPoint;
  // What is seen of the chart, by a button or by hand: Plotly draws anew for a chosen point and for the dark, and forgets a range that a button set
  const seen = useRef<{ of: Figure | null; view: Record<string, unknown>; hidden: Hidden }>({ of: null, view: {}, hidden: new Set() });
  /** The point that was marked when the chart was last drawn. */
  const chosen = useRef<ChartPoint | null>(null);
  /** The bands hidden by now: Plotly tells of a click on the legend in another event than of a zoom, so they are read where they are asked for. */
  const hiddenNow = (): Hidden => (seen.current.hidden = hiddenBands((el.current as any)?.layout?.shapes, seen.current.hidden));
  /** Downloads the chart as it is seen, in the light on white: a picture goes into a paper or on a slide. */
  const save = useRef(() => {});
  save.current = () => {
    const node = el.current as any;
    if (!fig || !node?._fullLayout || !window.Plotly) return;
    const how = { compact, marked, hidden: hiddenNow() };
    const picture = pictureOf(node, drawingOf(fig, how, room), inTheLight(() => drawingOf(fig, how, room)));
    savePicture(picture, node.clientWidth, node.clientHeight, words ?? {}).catch(console.error);
  };

  /** What a printed page has in place of the chart on the screen, which stays as it is: the light drawing of what is seen, for a sheet's width. */
  const paper = useRef<HTMLDivElement>(null);
  const print = useRef(() => {});
  print.current = () => {
    const node = el.current as any;
    if (!fig || !node?._fullLayout || !window.Plotly || !paper.current) return;
    const how = { compact, marked, hidden: hiddenNow() };
    const tall = hasPoints(fig) ? Math.min(380, Math.round(0.86 * height)) + taller(fig, SHEET - 50) : node.clientHeight;
    const light = inTheLight(() => drawingOf(fig, how, SHEET - 50));
    const picture = pictureOf(node, drawingOf(fig, how, room), light);
    picture.layout.xaxis.tickangle = light.layout.xaxis.tickangle;
    drawOnPaper(paper.current, picture, tall);
  };
  useEffect(() => onPrint(() => print.current(), () => clearPaper(paper.current)), []);

  // One function while the page is open: to a button that is another one each time Plotly makes the chart anew, and forgets what was hidden
  const saves = useCallback(() => save.current(), []);

  useEffect(() => {
    if (!fig || !el.current) return;
    let live = true;
    const node = el.current;
    loadPlotly().then(async (Plotly) => {
      if (!live) return;
      if (seen.current.of !== fig) seen.current = { of: fig, view: {}, hidden: new Set() };
      else hiddenNow();
      const t = drawingOf(fig, { compact, marked, hidden: seen.current.hidden }, room);
      // A double click goes back to what was drawn at first; Plotly's own way fits the axes to the data, off their ticks.
      // showSendToCloud: Plotly's own button would upload the chart, with its data, to Plotly's servers
      const config = { displaylogo: false, showSendToCloud: false, responsive: true, ...(hasPoints(fig) && { doubleClick: "reset" }), displayModeBar: window.matchMedia("(hover: none)").matches ? false : "hover",
        // Plotly's own camera takes the page's colours, light letters on nothing in the dark
        modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d", "toImage"], modeBarButtonsToAdd: [{ name: "picture", title: "Download PNG", icon: Plotly.Icons.camera, click: saves }] };
      await Plotly.react(node, { data: t.data, layout: { ...t.layout, uirevision: chartKey ?? "chart" }, frames: t.frames, config });
      if (!live) return;
      const size = (node as any)._fullLayout?._size;
      if (size && hasPoints(fig)) setBeside(size.l + size.r);
      const all = fitted(fig);
      // With the lines, ticks, and restored shading that go with the whole of a chart, where a claim shows a part of it and that was left
      const atWholeY = Array.isArray(all["yaxis.range"]) && String(seen.current.view["yaxis.range"]) === String(all["yaxis.range"]);
      const viewX = seen.current.view["xaxis.range"] as [string | number, string | number] | undefined;
      const viewYRaw = seen.current.view["yaxis.range"] as [number, number] | undefined;
      const isLog = fig.layout?.yaxis?.type === "log";
      const viewYLinear: [number, number] | undefined = Array.isArray(viewYRaw)
        ? (isLog ? [10 ** Number(viewYRaw[0]), 10 ** Number(viewYRaw[1])] : [Number(viewYRaw[0]), Number(viewYRaw[1])])
        : undefined;
      const wholeX = wholeXEnds(fig);
      const isWholeX = !viewX || (wholeX && String(viewX) === String(wholeX));
      const sameAsFig =
        (!viewX || String(viewX) === String(fig.layout?.xaxis?.range)) &&
        (!viewYRaw || String(viewYRaw) === String(fig.layout?.yaxis?.range));
      const before = atWholeY
        ? { ...seen.current.view, ...shapesFor(fig, compact, seen.current.hidden, room, isWholeX ? undefined : viewX), ...all }
        : !sameAsFig && (viewX || viewYLinear)
          ? { ...seen.current.view, ...shapesFor(fig, compact, seen.current.hidden, room, viewX, viewYLinear, false) }
          : seen.current.view;
      if (Object.keys(before).length && String(Object.values(before)) !== String(Object.values(viewOf(node)))) await Plotly.relayout(node, before);
      if (!live) return;
      // A link to a point of a line that was hidden, or outside what is shown, has it seen
      if (marked && (node as any)._fullData?.at(marked.trace)?.visible === "legendonly") {
        const its = t.data.flatMap((one, i) => (i === marked.trace || one?.meta?.mark || (areDots(one) && one.meta.dots_of === fig.data.at(marked.trace)?.meta?.series) ? [i] : []));
        // It was hidden again after its point was chosen: a change of theme does not bring it back, nor its dot alone
        await Plotly.restyle(node, { visible: chosen.current === marked ? "legendonly" : true }, its);
      }
      chosen.current = marked;
      const along = marked && (node as any)._fullLayout?.xaxis;
      if (along?.range && along.type !== "category") {
        const [at, from, to] = [along.d2l(standsAt(fig.data.at(marked!.trace), marked!.x)), ...along.range.map((one: unknown) => along.r2l(one))];
        if (at < Math.min(from, to) || at > Math.max(from, to)) {
          await Plotly.relayout(node, whole(fig, compact, seen.current.hidden, room));
          if (live) {
            seen.current.view = viewOf(node);
            setRange("All");
          }
        }
      }
      if (!live) return;
      scalable(node);
      (node as any).removeAllListeners?.("plotly_afterplot");
      (node as any).on?.("plotly_afterplot", () => scalable(node));
      // Of a double click, which goes back to the whole, neither click chooses a point: one is taken once no second comes
      let [waits, doubled] = [0, -Infinity];
      (node as any).removeAllListeners?.("plotly_click");
      (node as any).on?.("plotly_click", (event: any) => {
        const hit = clicked(event, node);
        const to = hit && addressOf(fig, hit.curveNumber, hit.pointIndex);
        window.clearTimeout(waits);
        if (to && performance.now() - doubled > SECOND_CLICK) waits = window.setTimeout(() => live && told.current?.(to), SECOND_CLICK);
      });
      // Back from the whole of a chart to the part that a claim shows, its lines come back with its axes
      (node as any).removeAllListeners?.("plotly_doubleclick");
      (node as any).on?.("plotly_doubleclick", () => {
        window.clearTimeout(waits);
        doubled = performance.now();
      });
      if (hasPoints(fig) && Array.isArray(fig.layout.yaxis?.range)) (node as any).on?.("plotly_doubleclick", () => setTimeout(() => {
        if (!live) return;
        const back = fig.layout.shapes ? themed(fig, compact) : null;
        const backShapes = back ? { shapes: wrapShapes(fig, back.layout.shapes, hiddenNow(), room), showlegend: fig.layout.showlegend, "margin.t": wordsOf(fig, room).top } : {};
        Plotly.relayout(node, { ...backShapes, ...upright("yaxis", fig.layout.yaxis.range, fig.layout.yaxis.tickvals) });
        setRange(axes?.xaxis ? "" : "All");
      }));
      // Zoomed by hand, no button says what is seen
      (node as any).removeAllListeners?.("plotly_relayout");
      (node as any).on?.("plotly_relayout", (change: any) => {
        const ends = wholeXEnds(fig);
        seen.current = { of: fig, view: viewOf(node), hidden: hiddenNow() };
        const along = seen.current.view["xaxis.range"];
        // Of a chart of eight years, 10Y shows the whole too, and stays the button that was pressed
        const pressed = (id: string) => {
          const years = RANGES.find((r) => r.id === id)?.years;
          return Boolean(years) && String(lastYears(fig, years!)) === String(along);
        };
        if (change?.["xaxis.autorange"] === true || (ends && along && String(along) === String(ends))) setRange((was) => (pressed(was) ? was : "All"));
        else if (change && "xaxis.range[0]" in change) setRange("");
      });
    }).catch((e) => {
      // Its file is its author's: one with a value no chart can have says so here, where it left an empty box
      console.error(e);
      if (live) setErr("This chart could not be drawn from its file.");
    });
    return () => {
      live = false;
    };
  }, [fig, theme, compact, marked, chartKey, laid]);

  // The node, kept: React has emptied the ref by the time this runs, and Plotly was never told to let the chart go
  useEffect(() => {
    const node = el.current;
    return () => void (node && window.Plotly?.purge(node));
  }, []);

  function pick(id: string, years: number) {
    setRange(id);
    if (!fig || !el.current || !window.Plotly) return;
    const xEnds = years ? lastYears(fig, years) : undefined;
    const hidden = hiddenNow();
    window.Plotly.relayout(el.current, xEnds ? { "xaxis.range": xEnds, ...shapesFor(fig, compact, hidden, room, xEnds), ...fitted(fig) } : whole(fig, compact, hidden, room));
  }

  return (
    <div>
      {toolbar && (
        <div className="mb-3 flex items-center justify-between gap-3 print:hidden">
          <div className={cx("flex gap-0.5 rounded-lg p-0.5", dated && "bg-surface-2")}>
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
              onClick={() => save.current()}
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
      <div className="cb-on-screen relative bg-surface" style={{ height: fig && hasPoints(fig) ? `calc(clamp(240px, 62vw, ${height}px) + ${taller(fig, room)}px)` : height }}>
        {!fig && !err && <div className="absolute inset-0 animate-pulse rounded-lg bg-surface-2" />}
        {err && <div className="grid h-full place-items-center text-[13px] text-ink-3">{err}</div>}
        <div ref={el} className="h-full w-full" />
      </div>
      <div ref={paper} className="cb-on-paper" aria-hidden />
      {address && fig && hasPoints(fig) && (
        <p className={cx("tnum mt-3 flex flex-wrap items-center gap-x-2 text-[12.5px] text-ink-3", !marked && "print:hidden")} data-part-hit={marked ? "" : undefined}>
          {marked ? (
            <>
              <span className="text-ink" title={value!.said === value!.whole ? undefined : value!.whole}>
                {marked.name}, {String(marked.x)}: {value!.said}
                {marked.unit ? ` ${marked.unit}` : ""}
              </span>
              <code>{`${address}#${point}`}</code>
              <CopyButton text={`${address}#${point}`} />
            </>
          ) : point?.includes("/") ? (
            <>This chart has no point at {point}.</>
          ) : (
            <>Click a point for the link that cites it.</>
          )}
        </p>
      )}
    </div>
  );
}
