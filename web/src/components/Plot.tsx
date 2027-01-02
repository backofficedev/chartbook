import { Download, Maximize2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { addressOf, areDots, digitsSaid, findPoint, hasPoints, hiddenBands, inRows, shadeRelayout, upright, withAxes, withHidden, withPoint, withWordsUnderThePointer, type AxisRanges, type ChartPoint } from "../chartPoint";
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

/** How many pixels a chart on this screen has for its legend. */
const onScreen = (): number => Math.min(window.innerWidth - 80, 900);

/** How many rows its legend has beyond two, which the chart's height has room for, where it is so wide. */
function moreRows(fig: Figure, room: number): number {
  const names = [...fig.data.filter((t) => !areDots(t)).map((t) => String(t.name ?? "")), ...(fig.layout?.shapes ?? []).filter((s: any) => s.showlegend).map((s: any) => String(s.name ?? ""))];
  const columns = Math.max(1, Math.floor(room / (45 + 6.6 * Math.max(...names.map((n) => n.length), 1))));
  if (columns === 1 && hasPoints(fig)) return Math.max(0, names.reduce((rows, n) => rows + inRows(n, letters(room)).length, 0) - 2);
  return Math.max(0, Math.ceil(names.length / columns) - 2);
}

/** How many letters of a name a legend so wide has room for, beside its sign. */
const letters = (room: number): number => Math.floor((room - 50) / 6.6);

/** The height that the names under bars take where there is no room for them side by side, and they stand aslant; else 0. */
function slantedNames(fig: Figure, room: number): number {
  if (!hasPoints(fig) || fig.layout?.xaxis?.type !== "category") return 0;
  const names = new Set(fig.data.flatMap((t) => (Array.isArray(t.x) ? t.x.map(String) : [])));
  const each = (room - 50) / Math.max(names.size, 1);
  const long = Math.max(...[...names].map((n) => n.length), 0) * 6.6;
  return long > each ? Math.round(long * 0.64) : 0; // the sine of 40 degrees
}

/** What the legend and the names under the axis take beyond a chart's usual height. */
const taller = (fig: Figure, room = onScreen()): number => 19 * moreRows(fig, room) + slantedNames(fig, room);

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
function wrapShapes(fig: Figure, shapes: any[] | undefined, hidden: Hidden, room = onScreen()): any[] | undefined {
  if (!hasPoints(fig) || !Array.isArray(shapes)) return shapes;
  return withHidden(shapes.map((s: any) => (s?.type === "rect" && s.showlegend && s.name ? { ...s, name: inRows(String(s.name), letters(room)).join("<br>") } : s)), hidden);
}

/** Restored or re-clipped shaded shapes + legend/margin state for a range button or replay after "All". */
function shapesFor(
  fig: Figure,
  compact: boolean,
  hidden: Hidden,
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
  const shapes = wrapShapes(fig, out.layout.shapes, hidden);
  return {
    shapes,
    ...(typeof patch.showlegend === "boolean" ? { showlegend: patch.showlegend } : {}),
    ...(out.layout.margin?.t != null ? { "margin.t": out.layout.margin.t } : {}),
  };
}

/** What a chart is told to show the whole of itself. */
function whole(fig: Figure, compact: boolean, hidden: Hidden): Record<string, unknown> {
  const ends = wholeXEnds(fig);
  return { ...(ends ? { "xaxis.range": ends } : { "xaxis.autorange": true }), ...shapesFor(fig, compact, hidden), ...fitted(fig) };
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

/** The figure as Plotly is given it: in the page's colours, its legend and names as there is room for them, and a dot on the chosen point. */
function drawingOf(fig: Figure, height: number, { compact, marked, hidden }: How, room = onScreen()): Figure {
  const plain = themed(withWordsUnderThePointer(fig), compact);
  // On a phone a long name goes on in a second row: what it ends with is what tells it from the next
  if (hasPoints(fig)) {
    plain.data = plain.data.map((t) => ({ ...t, name: inRows(String(t.name ?? ""), letters(room)).join("<br>") }));
    plain.layout.shapes = wrapShapes(fig, plain.layout.shapes, hidden, room);
  }
  // Its legend stands over the units of its axes, by pixels: Plotly measures it in parts of the chart's height
  if (hasPoints(fig)) plain.layout.legend = { ...plain.layout.legend, y: 1 + 25 / Math.max(height - 90 - taller(fig, room), 120) };
  // Down to the left: as Plotly slants them, the last one leaves a band free at the right of the chart
  if (slantedNames(fig, room)) plain.layout.xaxis = { ...plain.layout.xaxis, tickangle: -40 };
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
    const picture = pictureOf(node, drawingOf(fig, node.clientHeight, how), inTheLight(() => drawingOf(fig, node.clientHeight, how)));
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
    const light = inTheLight(() => drawingOf(fig, tall, how, SHEET - 50));
    const picture = pictureOf(node, drawingOf(fig, node.clientHeight, how), light);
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
      const t = drawingOf(fig, node.clientHeight, { compact, marked, hidden: seen.current.hidden });
      // A double click goes back to what was drawn at first; Plotly's own way fits the axes to the data, off their ticks.
      // showSendToCloud: Plotly's own button would upload the chart, with its data, to Plotly's servers
      const config = { displaylogo: false, showSendToCloud: false, responsive: true, ...(hasPoints(fig) && { doubleClick: "reset" }), displayModeBar: window.matchMedia("(hover: none)").matches ? false : "hover",
        // Plotly's own camera takes the page's colours, light letters on nothing in the dark
        modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d", "toImage"], modeBarButtonsToAdd: [{ name: "picture", title: "Download PNG", icon: Plotly.Icons.camera, click: saves }] };
      await Plotly.react(node, { data: t.data, layout: { ...t.layout, uirevision: chartKey ?? "chart" }, frames: t.frames, config });
      if (!live) return;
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
        ? { ...seen.current.view, ...shapesFor(fig, compact, seen.current.hidden, isWholeX ? undefined : viewX), ...all }
        : !sameAsFig && (viewX || viewYLinear)
          ? { ...seen.current.view, ...shapesFor(fig, compact, seen.current.hidden, viewX, viewYLinear, false) }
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
          await Plotly.relayout(node, whole(fig, compact, seen.current.hidden));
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
        const backShapes = back ? { shapes: wrapShapes(fig, back.layout.shapes, hiddenNow()), showlegend: fig.layout.showlegend, ...(back.layout.margin?.t != null ? { "margin.t": back.layout.margin.t } : {}) } : {};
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
  }, [fig, theme, compact, marked, chartKey]);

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
    window.Plotly.relayout(el.current, xEnds ? { "xaxis.range": xEnds, ...shapesFor(fig, compact, hidden, xEnds), ...fitted(fig) } : whole(fig, compact, hidden));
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
      <div className="cb-on-screen relative bg-surface" style={{ height: fig && hasPoints(fig) ? `calc(clamp(240px, 62vw, ${height}px) + ${taller(fig)}px)` : height }}>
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
