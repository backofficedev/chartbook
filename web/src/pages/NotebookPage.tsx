import { ChevronRight, Shield } from "lucide-react";
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { loadData, pipelineOf, site } from "../data";
import { notebookAbsent } from "../notebookAbsent";
import { sanitizeHtml } from "../safe";
import { newNonce, themeCss, widgetFrameDoc } from "../widgetFrame";
import { loadWidgets } from "../widgetsLoader";
import { token, useTheme } from "../theme";
import type { MystNode } from "../myst";
import { useMyst } from "../mystLoader";
import type { Glued } from "../sitePages";
import { EmbedsDrawnContext, LinksContext, Markdown, MystTree } from "../components/Myst";
import { drawnEmbeds } from "../embedBudget";
import { Plot } from "../components/Plot";
import { figureHeight, plainTitle } from "../plotTheme";
import { Card, CodeBlock, cx, Empty, PageHeader } from "../components/ui";
import { ScriptedHtml, useFrame } from "../components/Frame";
import { ReviewTimeline } from "../components/Reviews";
import { AssetCrumbs, Eyebrow, Freshness, HeadTags, MadeBy, NoteCollectionPager, NoteCollectionSide, NoteCollectionToc, NotePage, useRecord } from "./AssetPages";

type Out =
  | { t: "stream"; name: "stdout" | "stderr"; v: string }
  | { t: "error"; v: string }
  | { t: "plotly"; v: any }
  | { t: "html"; v: string; script?: boolean }
  | { t: "image"; mime: string; v: string }
  | { t: "md" | "latex" | "text"; v: string }
  | { t: "widget"; id: string; g: number; v: string };
type Cell = { t: "md"; src: string } | { t: "code"; src: string; n: number | null; out: Out[]; hide?: string[] };
/** A notebook's data (chartbook.writers.react.notebook_page): its cells, and each widget group's saved state, once. */
type NotebookData = { cells: Cell[]; widgets?: Record<string, unknown>[]; glue?: Record<string, Glued> };

// ---- ANSI colour, as Jupyter writes tracebacks and coloured logs ----------------

const ANSI_FG: Record<number, string> = {
  30: "var(--ink)", 31: "var(--bad)", 32: "var(--good)", 33: "var(--warn)", 34: "var(--s1)", 35: "var(--s7)", 36: "var(--s3)", 37: "var(--ink-3)",
  90: "var(--ink-3)", 91: "var(--bad)", 92: "var(--good)", 93: "var(--warn)", 94: "var(--s1)", 95: "var(--s7)", 96: "var(--s3)", 97: "var(--ink)",
};

export function Ansi({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  let style: { color?: string; fontWeight?: number; textDecoration?: string } = {};
  const re = /\x1b\[([\d;]*)m/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  const push = (s: string) => s && parts.push(Object.keys(style).length ? <span key={k++} style={{ ...style }}>{s}</span> : s);
  while ((m = re.exec(text))) {
    push(text.slice(last, m.index));
    last = re.lastIndex;
    const codes = (m[1] || "0").split(";").map(Number);
    for (let i = 0; i < codes.length; i++) {
      const c = codes[i];
      if (c === 0) style = {};
      else if (c === 1) style = { ...style, fontWeight: 650 };
      else if (c === 22) style = { ...style, fontWeight: undefined };
      else if (c === 4) style = { ...style, textDecoration: "underline" };
      else if (c === 39) style = { ...style, color: undefined };
      else if (ANSI_FG[c]) style = { ...style, color: ANSI_FG[c] };
      else if (c === 38 || c === 48) i += codes[i + 1] === 5 ? 2 : 4; // 256-colour and RGB: kept in default ink
    }
    style = Object.fromEntries(Object.entries(style).filter(([, v]) => v !== undefined));
  }
  push(text.slice(last).replace(/\x1b\[[\d;]*[A-Za-z]/g, ""));
  return <>{parts}</>;
}

// ---- HTML that runs scripts: in a frame of its own --------------------------------

const frameColors = () => ({
  ink: token("ink"), ink2: token("ink-2"), ink3: token("ink-3"), surface: token("surface"),
  surface2: token("surface-2"), line: token("line-strong"), accent: token("accent"),
});

/**
 * An ipywidget, drawn from the notebook's saved widget state. Always in a
 * sandboxed frame of its own, whatever the site (see widgetFrame.ts): the
 * widget code runs there, never in this page, and is loaded only by a page
 * that has a widget.
 *
 * The frame holds one document, the one written here. When it says it is
 * leaving that document, or loads a second one, something in it sent it
 * elsewhere (the widget code cleans the HTML that could, so these are the last
 * guards): the frame is removed, the output shows its text, and nothing from
 * the frame is taken any more. Its word that it is leaving comes first: the
 * page it goes to may never finish loading.
 */
function WidgetOutput({ o, state }: { o: Extract<Out, { t: "widget" }>; state: Record<string, unknown> }) {
  const [gone, setGone] = useState(false);
  const { ref, id, h, alive } = useFrame(() => setGone(true));
  const loads = useRef(0);
  const theme = useTheme();
  const first = useRef(theme);
  const onLoad = () => {
    loads.current += 1;
    const frame = ref.current?.contentWindow;
    if (loads.current > 1 || !frame) {
      alive.current = false;
      setGone(true);
      return;
    }
    // hand it the widget code (loaded once, the first time a page has a widget), or the output keeps its text
    loadWidgets().then((code) => alive.current && frame.postMessage({ cbWidgets: code }, "*"), () => undefined);
  };
  // the site's theme changes: the frame takes the new colours and keeps its widgets as they are
  useEffect(() => {
    const frame = ref.current?.contentWindow;
    if (frame && alive.current && loads.current === 1) frame.postMessage({ cbTheme: themeCss(frameColors(), theme) }, "*");
  }, [theme]);
  const doc = useMemo(
    () => widgetFrameDoc({ id, model: o.id, state, text: o.v, nonce: newNonce(), scheme: first.current, colors: frameColors() }),
    [o.id, o.v, state, id],
  );
  if (gone)
    return (
      <div>
        <pre className="max-h-72 overflow-auto border-l-2 border-line pl-4 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">{o.v}</pre>
        <div className="mt-1 flex items-center gap-1 text-[11.5px] text-ink-3">
          <Shield className="size-3" /> This widget tried to open another page, and was closed
        </div>
      </div>
    );
  return (
    <div>
      <iframe ref={ref} title="Widget" sandbox="allow-scripts" srcDoc={doc} onLoad={onLoad} className="w-full rounded-lg border border-line bg-surface" style={{ height: h }} />
      <div className="mt-1 flex items-center gap-1 text-[11.5px] text-ink-3">
        <Shield className="size-3" /> Widget, as the notebook saved it, in a frame of its own
      </div>
    </div>
  );
}

function LatexOutput({ text }: { text: string }) {
  const myst = useMyst();
  return myst ? <Markdown text={myst.latexOutputAsMyst(text)} numbered={false} /> : null;
}

function Output({ o }: { o: Out }) {
  const { untrusted: ctxUntrusted } = useContext(LinksContext);
  const isUntrusted = Boolean(site.untrusted || ctxUntrusted);
  switch (o.t) {
    case "stream":
      return (
        <pre className={cx("max-h-72 overflow-auto border-l-2 pl-4 font-mono text-[12px] leading-relaxed scrollbar-thin", o.name === "stderr" ? "border-warn bg-warn-soft/40 py-1 text-ink-2" : "border-line text-ink-2")}>
          <Ansi text={o.v} />
        </pre>
      );
    case "error":
      return (
        <pre className="max-h-96 overflow-auto rounded-lg border border-[color-mix(in_oklab,var(--bad)_30%,transparent)] bg-[color-mix(in_oklab,var(--bad)_6%,transparent)] px-4 py-3 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">
          <Ansi text={o.v} />
        </pre>
      );
    case "image":
      return <img src={`data:${o.mime};base64,${o.v}`} className={cx("max-w-full rounded-lg", o.mime !== "image/svg+xml" && "border border-line bg-white")} alt="" />;
    case "md":
      return <Markdown text={o.v} numbered={false} />;
    case "latex":
      return <LatexOutput text={o.v} />;
    case "text":
      return (
        <pre className="max-h-72 overflow-auto border-l-2 border-line pl-4 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">
          <Ansi text={o.v} />
        </pre>
      );
    case "plotly":
      return (
        <Card className="p-4">
          {plainTitle(o.v?.layout?.title) && <div className="mb-2 text-[14px] font-medium text-ink">{plainTitle(o.v?.layout?.title)}</div>}
          <Plot figure={o.v} height={figureHeight(o.v)} words={{ title: plainTitle(o.v?.layout?.title) }} compact />
        </Card>
      );
    case "widget":
      return <SavedWidget o={o} />;
    case "html":
      // someone else's site (laid out from a store) inserts no HTML at all: every piece is drawn in a sandbox
      return o.script || isUntrusted ? (
        <ScriptedHtml html={o.v} untrusted={isUntrusted} scripted={Boolean(o.script)} />
      ) : (
        <div className="nb-html max-h-[28rem] overflow-auto text-ink-2 scrollbar-thin" dangerouslySetInnerHTML={{ __html: sanitizeHtml(o.v) }} />
      );
  }
}

function Fold({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="group rounded-lg border border-line bg-surface">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 px-3 py-2 text-[12.5px] font-medium text-ink-3 hover:text-ink [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-3.5 transition group-open:rotate-90" />
        {label}
      </summary>
      <div className="space-y-3 px-3 pb-3">{children}</div>
    </details>
  );
}

function CodeCell({ c }: { c: Extract<Cell, { t: "code" }> }) {
  const hide = new Set(c.hide ?? []);
  const input = c.src ? (
    <div className="relative">
      <span className="tnum absolute -left-12 top-3 hidden w-10 text-right font-mono text-[11px] text-ink-3 xl:block">[{c.n ?? " "}]</span>
      <CodeBlock code={c.src} />
    </div>
  ) : null;
  const outputs = c.out.length ? (
    <div className="space-y-3">
      {c.out.map((o, j) => (
        <Output key={j} o={o} />
      ))}
    </div>
  ) : null;
  if (hide.has("hide-cell"))
    return (
      <Fold label="Show cell">
        {input}
        {outputs}
      </Fold>
    );
  return (
    <div className="space-y-3">
      {input && (hide.has("hide-input") ? <Fold label="Show code">{input}</Fold> : input)}
      {outputs && (hide.has("hide-output") ? <Fold label="Show output">{outputs}</Fold> : outputs)}
    </div>
  );
}

/** The saved state of each group of widgets the notebook's outputs show (a widget output names its group). */
const Widgets = createContext<Record<string, unknown>[]>([]);

function SavedWidget({ o }: { o: Extract<Out, { t: "widget" }> }) {
  const state = useContext(Widgets)[o.g];
  if (!state || typeof state !== "object") return <Output o={{ t: "text", v: o.v }} />;
  return <WidgetOutput o={o} state={state as Record<string, unknown>} />;
}

export function NotebookPage({ pipe, name, kind = "Notebook" }: { pipe: string; name: string; kind?: "Notebook" | "Note" }) {
  const r = useRecord(pipe, name, kind);
  const [cells, setCells] = useState<Cell[] | null>(null);
  const [widgets, setWidgets] = useState<Record<string, unknown>[]>([]);
  const [glue, setGlue] = useState<Record<string, Glued> | undefined>(undefined);
  const myst = useMyst();
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    // the writer wrote a data file only for a notebook it read (r.cells): else there is none to ask for
    if (r?.cells)
      loadData<NotebookData | Cell[]>("notebook", r.key).then(
        (d) => {
          setCells(Array.isArray(d) ? d : d.cells);
          setWidgets(Array.isArray(d) ? [] : (d.widgets ?? []));
          setGlue(Array.isArray(d) ? undefined : d.glue);
        },
        (e) => setErr(String(e)),
      );
  }, [r?.key]);
  // every markdown cell in one MyST document: equation numbers run on, references cross cells
  const blocks = useMemo<MystNode[] | null>(() => {
    if (!cells || !myst) return null;
    const b = myst.parseCells(cells.map((c) => (c.t === "md" ? c.src : "")));
    const first = b[0]?.children?.[0];
    if (cells[0]?.t === "md" && first?.type === "heading" && first.depth === 1) b[0] = { ...b[0], children: b[0].children!.slice(1) }; // the page carries the title
    return b;
  }, [cells, myst]);
  // the cells are one page: the cb: pictures drawn in place are counted among all of theirs
  const drawn = useMemo(() => drawnEmbeds((blocks ?? []).map((tree) => ({ tree, embeds: r?.cb_embeds }))).drawn, [blocks, r?.cb_embeds]);
  if (!r) return <Empty>No {kind === "Note" ? "note" : "notebook"} is called “{name}”.</Empty>;
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        <HeadTags r={r} />
      </PageHeader>
      {notebookAbsent(r, err) ? (
        <div className="mb-10">
          <Empty>{notebookAbsent(r, err)}</Empty>
        </div>
      ) : (
        !blocks && <div className="h-64 animate-pulse rounded-xl bg-surface-2" />
      )}
      <Widgets.Provider value={widgets}>
        {/* the pictures its markdown names by a relative path (../assets/a.png), copied into the site */}
        <LinksContext.Provider value={{ links: r.docs_links, pipe: pipelineOf(r)?.key, glue, cbLinks: r.cb_links, cbEmbeds: r.cb_embeds, untrusted: Boolean(site.untrusted || r.from_store) }}>
          <EmbedsDrawnContext.Provider value={drawn}>
            <div className={r.collection ? "grid grid-cols-[minmax(0,1fr)] gap-10 xl:grid-cols-[minmax(0,1fr)_280px]" : ""}>
              <div className={cx("space-y-6", !r.collection && "mx-auto max-w-[860px]")}>
                <NoteCollectionToc r={r} />
                {blocks && cells?.map((c, i) => (c.t === "md" ? <MystTree key={i} node={blocks[i]} className="text-[15.5px]" /> : <CodeCell key={i} c={c} />))}
                <NoteCollectionPager r={r} />
                <MadeBy r={r} />
                {(r.reviews ?? []).length > 0 && (
                  <div className="pt-4">
                    <ReviewTimeline reviews={r.reviews} />
                  </div>
                )}
              </div>
              {r.collection && (
                <aside className="space-y-8">
                  <NoteCollectionSide r={r} />
                </aside>
              )}
            </div>
          </EmbedsDrawnContext.Provider>
        </LinksContext.Provider>
      </Widgets.Provider>
    </>
  );
}

export function NoteOrNotebookPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Note");
  if (!r) return <Empty>No note is called “{name}”.</Empty>;
  if (r.format === "notebook" || r.cells || r.cell_count != null || r.unreadable || r.too_large) {
    return <NotebookPage pipe={pipe} name={name} kind="Note" />;
  }
  return <NotePage pipe={pipe} name={name} />;
}
