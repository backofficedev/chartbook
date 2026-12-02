import { ChevronRight, Shield } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { loadData, site } from "../data";
import { sanitizeHtml } from "../safe";
import { newNonce, widgetFrameDoc } from "../widgetFrame";
import { loadWidgets } from "../widgetsLoader";
import { token, useTheme } from "../theme";
import type { MystNode } from "../myst";
import { useMyst } from "../mystLoader";
import { Markdown, MystTree } from "../components/Myst";
import { Plot } from "../components/Plot";
import { Card, CodeBlock, cx, Empty, PageHeader } from "../components/ui";
import { AssetCrumbs, Eyebrow, Freshness, useRecord } from "./AssetPages";

type Out =
  | { t: "stream"; name: "stdout" | "stderr"; v: string }
  | { t: "error"; v: string }
  | { t: "plotly"; v: any }
  | { t: "html"; v: string; script?: boolean }
  | { t: "image"; mime: string; v: string }
  | { t: "md" | "latex" | "text"; v: string }
  | { t: "widget"; id: string; state: Record<string, unknown>; v: string };
type Cell = { t: "md"; src: string } | { t: "code"; src: string; n: number | null; out: Out[]; hide?: string[] };

// ---- ANSI colour, as Jupyter writes tracebacks and coloured logs ----------------

const ANSI_FG: Record<number, string> = {
  30: "var(--ink)", 31: "var(--s8)", 32: "var(--good)", 33: "var(--warn)", 34: "var(--s1)", 35: "var(--s5)", 36: "var(--s3)", 37: "var(--ink-3)",
  90: "var(--ink-3)", 91: "var(--s8)", 92: "var(--good)", 93: "var(--warn)", 94: "var(--s1)", 95: "var(--s5)", 96: "var(--s3)", 97: "var(--ink)",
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

let frames = 0;

/** A frame's name, and its height as the frame reports it, so that it fits its content. */
function useFrame() {
  const ref = useRef<HTMLIFrameElement>(null);
  const [h, setH] = useState(160);
  const id = useMemo(() => `cb-frame-${++frames}`, []);
  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      if (e.source === ref.current?.contentWindow && e.data?.cbFrame === id) setH(Math.min(4000, Math.max(40, e.data.h)));
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [id]);
  return { ref, id, h };
}

/**
 * An ipywidget, drawn from the notebook's saved widget state. Always in a
 * sandboxed frame of its own, whatever the site (see widgetFrame.ts): the
 * widget code runs there, never in this page, and is loaded only by a page
 * that has a widget.
 */
function WidgetOutput({ o }: { o: Extract<Out, { t: "widget" }> }) {
  const { ref, id, h } = useFrame();
  const theme = useTheme();
  // the frame has loaded: hand it the widget code (loaded once, the first time a page has a widget)
  const onLoad = () => {
    const frame = ref.current?.contentWindow;
    if (frame) loadWidgets().then((code) => frame.postMessage({ cbWidgets: code }, "*"), () => undefined); // or the output keeps its text
  };
  const doc = useMemo(
    () =>
      widgetFrameDoc({
        id,
        model: o.id,
        state: o.state,
        text: o.v,
        nonce: newNonce(),
        scheme: theme,
        colors: {
          ink: token("ink"), ink2: token("ink-2"), ink3: token("ink-3"), surface: token("surface"),
          surface2: token("surface-2"), line: token("line-strong"), accent: token("accent"),
        },
      }),
    [o, id, theme],
  );
  return (
    <div>
      <iframe ref={ref} title="Widget" sandbox="allow-scripts allow-popups" srcDoc={doc} onLoad={onLoad} className="w-full rounded-lg border border-line bg-surface" style={{ height: h }} />
      <div className="mt-1 flex items-center gap-1 text-[11.5px] text-ink-3">
        <Shield className="size-3" /> Widget, as the notebook saved it, in a frame of its own
      </div>
    </div>
  );
}

/**
 * Output that runs scripts (Altair, Bokeh, folium) is drawn in a
 * sandboxed frame: its scripts run, but they cannot reach this page, its data,
 * or the viewer's storage. The frame reports its height so it fits its content.
 */
function ScriptedHtml({ html }: { html: string }) {
  const { ref, id, h } = useFrame();
  const ink = getComputedStyle(document.documentElement).getPropertyValue("--ink-2");
  const doc = `<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:transparent;color:${ink};font:13px/1.5 "Inter Variable",system-ui,sans-serif}</style></head><body><div id="cb-root" style="display:flow-root">${html}</div><script>(function(){var r=document.getElementById("cb-root");var p=function(){parent.postMessage({cbFrame:${JSON.stringify(id)},h:Math.ceil(r.getBoundingClientRect().height)+2},"*")};addEventListener("load",p);new ResizeObserver(p).observe(r);p()})()</script></body></html>`;
  return (
    <div>
      <iframe ref={ref} title="Interactive output" sandbox="allow-scripts allow-popups" srcDoc={doc} className="w-full rounded-lg border border-line bg-surface" style={{ height: h }} />
      <div className="mt-1 flex items-center gap-1 text-[11.5px] text-ink-3">
        <Shield className="size-3" /> Interactive output, run in a frame of its own
      </div>
    </div>
  );
}

function LatexOutput({ text }: { text: string }) {
  const myst = useMyst();
  return myst ? <Markdown text={myst.latexOutputAsMyst(text)} numbered={false} /> : null;
}

function Output({ o }: { o: Out }) {
  switch (o.t) {
    case "stream":
      return (
        <pre className={cx("max-h-72 overflow-auto border-l-2 pl-4 font-mono text-[12px] leading-relaxed scrollbar-thin", o.name === "stderr" ? "border-warn bg-warn-soft/40 py-1 text-ink-2" : "border-line text-ink-2")}>
          <Ansi text={o.v} />
        </pre>
      );
    case "error":
      return (
        <pre className="max-h-96 overflow-auto rounded-lg border border-[color-mix(in_oklab,var(--s8)_30%,transparent)] bg-[color-mix(in_oklab,var(--s8)_6%,transparent)] px-4 py-3 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">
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
          <Plot figure={o.v} height={380} compact />
        </Card>
      );
    case "widget":
      return <WidgetOutput o={o} />;
    case "html":
      // someone else's site (laid out from a store) inserts no HTML at all: every piece is drawn in a sandbox
      return o.script || site.untrusted ? (
        <ScriptedHtml html={o.v} />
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

export function NotebookPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Notebook");
  const [cells, setCells] = useState<Cell[] | null>(null);
  const myst = useMyst();
  useEffect(() => {
    if (r) loadData<Cell[]>("notebook", r.key).then(setCells);
  }, [r?.key]);
  // every markdown cell in one MyST document: equation numbers run on, references cross cells
  const blocks = useMemo<MystNode[] | null>(() => {
    if (!cells || !myst) return null;
    const b = myst.parseCells(cells.map((c) => (c.t === "md" ? c.src : "")));
    const first = b[0]?.children?.[0];
    if (cells[0]?.t === "md" && first?.type === "heading" && first.depth === 1) b[0] = { ...b[0], children: b[0].children!.slice(1) }; // the page carries the title
    return b;
  }, [cells, myst]);
  if (!r) return <Empty>No notebook is called “{name}”.</Empty>;
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />} />
      {!blocks && <div className="h-64 animate-pulse rounded-xl bg-surface-2" />}
      <div className="mx-auto max-w-[860px] space-y-6">
        {blocks && cells?.map((c, i) => (c.t === "md" ? <MystTree key={i} node={blocks[i]} className="text-[15.5px]" /> : <CodeCell key={i} c={c} />))}
      </div>
    </>
  );
}
