// What a write-up's `![caption](cb:...)` draws in place: a chart, a table or a
// claim's values, from the record the writer resolved (cb_embeds). Nothing here
// reads the write-up's own HTML: a .tex table is drawn from chartbook.texir's
// IR, a chart or HTML table only in a sandboxed frame.
import { own } from "../own";
import { Link } from "@tanstack/react-router";
import { createElement, type ReactNode } from "react";
import { ChartFrame } from "./ChartFrame";
import { MathBox } from "./MathBox";
import { boxedMath, byId, pipelineOf, site, useNativePlot, type CbEmbed, type CbLink, type Rec, type TexRun, type TexTable as TexIR } from "../data";
import { pdfShown, tableDisplayKind, titleOf, withheldWords } from "../exhibit";
import { useMyst } from "../mystLoader";
import { crossHref, cutWords, withoutCharts } from "../text";
import { leaves as flatLeaves, shortText, shownColumns } from "../claimValues";
import { keptWithNext, partialRules, type CellRule } from "../texRules";
import { Markdown } from "./Myst";
import { Plot } from "./Plot";
import { RowsTable } from "./RowsTable";
import { cx } from "./ui";

/** How many rows of values or a table an embed shows; its page has them all, and a line under it says so. */
export const EMBED_ROWS = 20;

const ALIGN = { l: "left", c: "center", r: "right" } as const;

// The elements and attributes KaTeX writes (HTML, MathML and its SVG for wide accents and roots): any other is dropped
const KATEX_TAGS = new Set([
  "span", "math", "semantics", "annotation", "mrow", "mi", "mo", "mn", "ms", "mtext", "mspace", "msup", "msub", "msubsup",
  "mfrac", "msqrt", "mroot", "mover", "munder", "munderover", "mtable", "mtr", "mtd", "mstyle", "mpadded", "mphantom",
  "menclose", "svg", "path", "line", "g", "rect",
]);
const KATEX_ATTRS = new Set([
  "aria-hidden", "xmlns", "encoding", "viewbox", "d", "width", "height", "preserveaspectratio", "mathvariant", "stretchy",
  "fence", "separator", "lspace", "rspace", "accent", "accentunder", "columnalign", "rowspacing", "columnspacing",
  "displaystyle", "scriptlevel", "x1", "y1", "x2", "y2", "stroke-width", "linethickness", "mathcolor", "minsize", "maxsize",
  "symmetric", "largeop", "movablelimits", "notation", "depth", "voffset", "x", "y",
]);
const REACT_NAME: Record<string, string> = { viewbox: "viewBox", preserveaspectratio: "preserveAspectRatio", "stroke-width": "strokeWidth" };
const camel = (p: string) => (p.startsWith("--") ? p : p.replace(/-([a-z])/g, (_, c) => c.toUpperCase()));

/** A style attribute as React's object; a value naming url() (nothing KaTeX writes) is dropped. */
function styleOf(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const decl of text.split(";")) {
    const at = decl.indexOf(":");
    if (at < 0) continue;
    const prop = decl.slice(0, at).trim().toLowerCase();
    const value = decl.slice(at + 1).trim();
    if (prop && value && !/url\s*\(|expression\s*\(/i.test(value)) out[camel(prop)] = value;
  }
  return out;
}

function toReact(node: Node, key: number): ReactNode {
  if (node.nodeType === 3) return node.nodeValue;
  if (node.nodeType !== 1) return null;
  const el = node as Element;
  const tag = el.localName.toLowerCase();
  if (!KATEX_TAGS.has(tag)) return null;
  const props: Record<string, any> = { key };
  for (const attr of Array.from(el.attributes)) {
    const name = attr.name.toLowerCase();
    if (name === "class") props.className = attr.value;
    else if (name === "style") props.style = styleOf(attr.value);
    else if (KATEX_ATTRS.has(name)) props[own(REACT_NAME, name) ?? name] = attr.value;
  }
  return createElement(tag, props, ...Array.from(el.childNodes).map((c, i) => toReact(c, i)));
}

/**
 * One formula as React elements: KaTeX's output (trust off, bounded) read by the browser's parser and
 * rebuilt from the elements and attributes above alone, so no text of the table is ever set as HTML.
 */
export function MathRun({ tex, render }: { tex: string; render: (tex: string) => string }) {
  const doc = new DOMParser().parseFromString(`<body>${render(tex)}</body>`, "text/html");
  const drawn = Array.from(doc.body.childNodes).map((c, i) => toReact(c, i));
  return boxedMath ? <MathBox>{drawn}</MathBox> : <>{drawn}</>;
}

/** A cell's runs: text as text, bold and italic as <strong> and <em>, a superscript as <sup>, math as KaTeX or, until KaTeX loads, its TeX. */
export function TexRuns({ runs }: { runs: TexRun[] }) {
  const myst = useMyst();
  return (
    <>
      {runs.map((run, i) =>
        run.t === "sup" ? (
          <sup key={i}>{run.v}</sup>
        ) : run.t === "b" ? (
          <strong key={i}>{run.v}</strong>
        ) : run.t === "i" ? (
          <em key={i}>{run.v}</em>
        ) : run.t === "math" ? (
          myst ? <MathRun key={i} tex={run.v} render={myst.renderMath} /> : <code key={i}>{run.v}</code>
        ) : (
          <span key={i}>{run.v}</span>
        ),
      )}
    </>
  );
}

/** A \\cmidrule or \\cline over a cell: a line at its top edge, in from the end it is trimmed at. */
const PartialRule = ({ rule }: { rule: CellRule }) => (
  <span
    aria-hidden
    className="absolute top-0 border-t border-line-strong"
    style={{ left: `calc(${rule.from * 100}% + ${rule.trimLeft ? 8 : 0}px)`, right: `calc(${(1 - rule.to) * 100}% + ${rule.trimRight ? 8 : 0}px)` }}
  />
);

/** A .tex table, as chartbook.texir read it: its rules, spans, alignments, and each \cbcheck cell's check as its title. */
export function TexTable({ ir, className }: { ir: TexIR; className?: string }) {
  const head = ir.rows.filter((r) => r.section === "head");
  const body = ir.rows.filter((r) => r.section !== "head");
  const group = (tag: "thead" | "tbody", rows: TexIR["rows"]) => {
    if (!rows.length) return false;
    const partial = partialRules(rows);
    const kept = keptWithNext(rows);
    return createElement(
      tag,
      null,
      rows.map((row, i) => {
        let col = 0;
        const ruled = row.rule && row.rule !== "partial";
        return (
          <tr key={i} data-kept={kept[i] || undefined} className={cx(ruled && (row.rule === "mid" || row.rule === "line" ? "border-t border-line-strong" : "border-t-2 border-ink-3"))}>
            {row.cells.map((cell, j) => {
              const align = cell.align ?? ir.columns[col] ?? "l";
              col += cell.colspan ?? 1;
              return createElement(
                tag === "thead" ? "th" : "td",
                {
                  key: j,
                  colSpan: (cell.colspan ?? 1) > 1 ? cell.colspan : undefined,
                  rowSpan: (cell.rowspan ?? 1) > 1 ? cell.rowspan : undefined,
                  title: cell.tip || undefined,
                  style: { textAlign: ALIGN[align] ?? "left" },
                  className: cx("whitespace-nowrap px-3 py-1.5", partial[i][j].length > 0 && "relative", tag === "thead" && "font-medium text-ink", cell.check && "decoration-dotted underline-offset-2 hover:underline"),
                },
                <>
                  {partial[i][j].map((rule, k) => (
                    <PartialRule key={k} rule={rule} />
                  ))}
                  <TexRuns runs={cell.runs} />
                </>,
              );
            })}
          </tr>
        );
      }),
    );
  };
  return (
    <div className={cx("overflow-x-auto scrollbar-thin", className)}>
      {/* as wide as the table, whose cells do not wrap: its notes begin at its left edge, and wrap at its right one */}
      <div className="mx-auto w-min min-w-[min(100%,18rem)]">
        <table className={cx("cb-tex-table tnum text-[13.5px] text-ink-2", ir.bottom_rule && "border-b-2 border-ink-3")}>
          {ir.caption && (
            <caption className="caption-top pb-2 text-[13px] text-ink-2">
              <TexRuns runs={ir.caption} />
            </caption>
          )}
          {group("thead", head)}
          {group("tbody", body)}
        </table>
        {ir.notes && ir.notes.length > 0 && (
          <div className="mt-2 space-y-0.5 text-[12px] text-ink-3">
            {ir.notes.map((n, i) => (
              <p key={i}>
                <TexRuns runs={n} />
              </p>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/** A claim's or table's values as `part = value unit`, nested tables flattened by "/", an estimate ({value, se, …}) one leaf. */
export const leaves = (values: Record<string, any>): [string, any][] => flatLeaves(values, EMBED_ROWS);

function ValuesTable({ values }: { values: Record<string, any> }) {
  return (
    <table className="cb-embed-table tnum w-full text-[13px]">
      <tbody className="divide-y divide-line">
        {leaves(values).map(([part, v]) => (
          <tr key={part}>
            <td className="whitespace-nowrap px-3 py-1.5 font-mono text-[12.5px] text-ink-3">#{part}</td>
            <td className="px-3 py-1.5 font-mono text-ink">{shortText(v)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * A table's or chart's own file: an HTML one in a sandboxed frame (never same-origin), a picture as a picture. A PDF
 * is framed with no sandbox in the user's own site (Chrome shows none in a sandboxed frame), and is a link in a site
 * laid out from a store (pdfShown).
 */
export function ExhibitFile({ r, height = 460, preview = false }: { r: Rec; height?: number; preview?: boolean }) {
  const file: string | undefined = preview ? r.preview_file : r.file;
  const kind = preview ? r.preview_kind : r.file_kind;
  if (!file) return null;
  const title = titleOf(r);
  if (kind === "image") return <img src={file} alt={title} className="mx-auto max-w-full rounded-lg bg-white" />;
  if (kind === "pdf") {
    if (pdfShown(site.untrusted, r.from_store) === "link") {
      return (
        <>
          {!preview && r.preview_file && r.preview_kind === "image" && <ExhibitFile r={r} height={height} preview />}
          <a href={file} target="_blank" rel="noopener noreferrer" className="text-[13px] text-accent underline">
            Open the PDF of {title}
          </a>
        </>
      );
    }
    return <iframe src={file} title={title} style={{ height }} className="w-full rounded-lg bg-white" />;
  }
  if (kind !== "html") return null;
  return <iframe src={file} title={title} sandbox="allow-scripts" style={{ height }} className="w-full rounded-lg bg-white" />;
}

/**
 * A .md table's text, as Markdown through the site's safe renderer: no file links of its own, its cb: links
 * those the writer resolved (md_cb_links) as a write-up's are, its math KaTeX's (trust off) as in prose.
 */
export function MarkdownTable({ text, cbLinks, className }: { text: string; cbLinks?: Record<string, CbLink>; className?: string }) {
  return (
    <div className={cx("overflow-x-auto scrollbar-thin", className)}>
      <Markdown text={text} links={{}} cbLinks={cbLinks ?? {}} numbered={false} />
    </div>
  );
}

/** How a table is drawn: its IR, its own file, its Markdown, or its preview; null when none of these is in the site. */
export function tableDisplay(r: Rec, height: number): ReactNode {
  switch (tableDisplayKind(r)) {
    case "tex":
      return <TexTable ir={r.tex!} />;
    case "file":
      return <ExhibitFile r={r} height={height} />;
    case "md":
      return <MarkdownTable text={r.md_text!} cbLinks={r.md_cb_links} />;
    case "preview":
      return <ExhibitFile r={r} height={height} preview />;
    default:
      return null;
  }
}

/** What a record draws in an embed; null when it has nothing to draw, and the embed is its caption, a link. *axes* are the limits a chart is shown with, and *all* is the link to the rest of one that is cut. */
function drawn(r: Rec, axes?: CbEmbed["axes"], all?: ReactNode): ReactNode {
  if (r.kind === "Chart") {
    if (r.file && (r.file_kind === "image" || r.file_kind === "pdf")) return <ExhibitFile r={r} height={380} />;
    if (r.file && !useNativePlot(r)) return <ChartFrame src={r.file} title={r.name} height={420} />;
    if (r.figure) return <Plot chartKey={r.key} height={380} axes={axes} words={{ title: r.name, note: r.caption, sources: r.sources_line }} />;
    if (r.preview_file) return <ExhibitFile r={r} height={380} preview />;
    return r.withheld ? <p className="text-[13px] text-ink-3">{withheldWords(r)}</p> : null;
  }
  if (r.kind === "Table") {
    const display = tableDisplay(r, 360);
    if (display) return display;
  }
  const values = r.values && typeof r.values === "object" && Object.keys(r.values).length > 0;
  const table = r.table && shownColumns(r.table.columns, r.table.rows ?? []).length > 0;
  // what a claim says, above the numbers it says it with; a cb: picture in it is a link, not an embed in an embed
  const says = r.kind === "Claim" && r.body ? <Markdown text={withoutCharts(r.body)} links={{}} cbLinks={r.body_cb_links ?? {}} cbEmbeds={{}} pipe={pipelineOf(r)?.key} numbered={false} /> : null;
  if (!says && !values && !table) return null;
  const cut = values ? cutWords(EMBED_ROWS, flatLeaves(r.values!).length, "value") : table ? cutWords(EMBED_ROWS, r.table!.row_count ?? r.table!.rows.length, "row") : undefined;
  return (
    <div className="space-y-3">
      {says}
      {(values || table) && <div className="overflow-x-auto scrollbar-thin">{values ? <ValuesTable values={r.values!} /> : <RowsTable table={r.table!} limit={EMBED_ROWS} />}</div>}
      {cut && (
        <p data-cut="" className="text-[12.5px] text-ink-3">
          {cut}. {all}
        </p>
      )}
    </div>
  );
}

/** A link to the page of what an embed shows. */
function ToPage({ embed, children }: { embed: CbEmbed; children: ReactNode }) {
  const elsewhere = crossHref(embed.href);
  if (elsewhere)
    return (
      <a href={elsewhere} title={embed.tooltip}>
        {children}
      </a>
    );
  return (
    <Link to={embed.to as any} params={embed.params as any} search={embed.search as any} title={embed.tooltip}>
      {children}
    </Link>
  );
}

/** The caption: the words of the picture's alt text, a link to the record's page. */
const Caption = ({ embed, alt, r }: { embed: CbEmbed; alt: string; r?: Rec }) => <ToPage embed={embed}>{alt || (r ? titleOf(r) : (embed.name ?? embed.id))}</ToPage>;

/** An embed in place: what its record draws, under it the caption as a link. Inline (in a sentence) it is the link alone. */
export function CbEmbedView({ embed, alt, inline = false }: { embed: CbEmbed; alt: string; inline?: boolean }) {
  const newest = byId.get(embed.id);
  // a claim cited at an earlier snapshot says what it said there; its links lead to what it says now, so they are left out
  const r = newest && embed.held ? { ...newest, body: undefined, values: undefined, table: undefined, body_cb_links: undefined, ...embed.held } : newest;
  // another project's chart, which this site has no page of, or one as an older snapshot had it: the writer put its figure beside the site's own
  const theirs = embed.chart && <Plot chartKey={embed.chart} height={380} axes={embed.axes} words={{ title: embed.name ?? newest?.name, note: embed.caption ?? newest?.caption, sources: embed.sources_line ?? newest?.sources_line }} />;
  const body = !inline && embed.block ? theirs || (r && drawn(r, embed.axes, !embed.held && <ToPage embed={embed}>See all</ToPage>)) : null;
  const note = r ? r.kind === "Chart" && r.caption : embed.caption;
  const sources = r ? r.kind === "Chart" && r.sources_line : embed.sources_line;
  const limits = embed.limits && <span className="text-ink-3"> ({embed.limits})</span>;
  if (!body) {
    const link = <Caption embed={embed} alt={alt} r={r} />;
    // alone in its paragraph, it is a paragraph still: two in a row ran together
    return inline ? link : <p>{link}{limits}</p>;
  }
  return (
    <figure className="not-prose my-6 rounded-xl border border-line bg-surface p-4 shadow-card">
      {body}
      <figcaption className="mt-3 text-[13px] text-ink-2">
        <Caption embed={embed} alt={alt} r={r} />
        {limits}
        {note && <span className="mt-0.5 block text-[12px] text-ink-3">Note: {note}</span>}
        {sources && <span className="mt-0.5 block text-[12px] text-ink-3">{sources}</span>}
        {embed.pinned && (
          <span className="mt-0.5 block text-[12px] text-ink-3">
            {embed.held || embed.chart ? `As pinned at ${embed.pinned}. The newest snapshot differs.` : `Drawn as the newest snapshot has it; this pipeline pins ${embed.pinned}.`}
          </span>
        )}
      </figcaption>
    </figure>
  );
}
