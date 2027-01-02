// The site's data: what the writer dropped beside the shell (site.js), and
// the per-chart and per-notebook files it loads when a page opens. The shapes
// are the index's records (docs_src/design/index-schema.md) plus the few
// things the writer read from the files they name.
import { own } from "./own";
import type { ChartLine } from "./chartLines";
import { isGone } from "./gone";
import type { ReviewStanding } from "./snapshotWords";
import { hueOf, huesOf } from "./pipelineHues";
import { counted, dayOf, localDate } from "./text";

export type Kind = "Catalog" | "Pipeline" | "Dataframe" | "Chart" | "Model" | "Notebook" | "Note" | "NoteCollection" | "File" | "Claim" | "Table";

export interface CbLink {
  to?: string;
  params?: Record<string, string>;
  href?: string;
  search?: Record<string, string>;
  part?: string;
  tooltip?: string;
  /** Of an asset whose newest snapshot differs from the one the citing pipeline pins: that one, "d7addab (2026-12-27)" */
  pinned?: string;
}

/** An embed's route (a CbLink) with the record it draws, and whether it stands alone in its paragraph. */
export interface CbEmbed extends CbLink {
  id: string;
  kind: Kind;
  /** Whether its record has anything to draw (a note has not: its picture is a link); missing means it has */
  drawable?: boolean;
  /** Of a claim cited at an earlier snapshot (`pinned`): what it said there, which is what is drawn */
  held?: { body?: string; values?: Record<string, any>; table?: Rec["table"] };
  /** Of a chart shown with limits (chartbook.shown): where each axis begins and ends, and the limits in words */
  axes?: Partial<Record<"xaxis" | "yaxis" | "yaxis2", [string | number, string | number]>>;
  limits?: string;
  /** Of another project's chart, which the site has no record of: the key of its figure (loadData), and the words beside it */
  chart?: string;
  name?: string;
  caption?: string;
  sources_line?: string;
  /** For one picture: whether the page draws it in place (embedBudget.ts reads the tree; the writer never says) */
  block?: boolean;
}

/** chartbook.texir's table: rows of cells, each cell runs of text, math or a superscript. */
export interface TexRun {
  /** b and i: bold and italic words (\textbf, \textit), drawn as <strong> and <em> */
  t: "text" | "math" | "sup" | "b" | "i";
  v: string;
}
export interface TexCell {
  runs: TexRun[];
  colspan?: number;
  rowspan?: number;
  align?: "l" | "c" | "r";
  check?: string;
  tip?: string;
}
export interface TexRow {
  section: "head" | "body" | "foot";
  rule?: "top" | "mid" | "bottom" | "line" | "partial";
  /** The columns each \\cmidrule or \\cline above the row is under, from 1, and the ends it is trimmed at ("", "l", "r", "lr") */
  partial?: [number, number, string][];
  cells: TexCell[];
}
export interface TexTable {
  caption?: TexRun[];
  columns: ("l" | "c" | "r")[];
  rows: TexRow[];
  bottom_rule?: boolean;
  notes?: TexRun[][];
}

export interface Snapshot {
  commit: string;
  made_at: string;
  name: string;
  store: string;
  changes?: string | number;
  changed?: boolean;
  words?: string;
  row_count?: number;
  size_bytes?: number;
  last?: string;
  content_hash?: string;
  /** For an asset: whether this snapshot holds it */
  present?: boolean;
  /** Of a pipeline's, in a catalog: whether its own site was built */
  rendered?: boolean;
  /** Why this snapshot's index is not read: it was not recorded, or cannot be read here */
  no_index?: string;
  /** Of one made with `--as-is` where a snapshot would have been refused: why, as every site says it */
  let_through?: string;
  /** This snapshot's own site (notebooks, write-ups), when the catalog built one */
  href?: string;
}

/** A version of a model, newest first in its record: which snapshot made it, the labels the pipeline gives it, and its scores */
export interface ModelVersion {
  version: string;
  made_at: string;
  commit: string;
  labels: string[];
  metrics: Record<string, unknown>;
  /** The one the page is of */
  current?: boolean;
}

export interface ReviewRecord {
  id: string;
  asset: string;
  target_hash: string;
  /** pipeline: of a whole dependency at one commit, shown on the page of the pipeline that recorded it */
  scope: "method" | "text" | "file" | "numbers" | "pipeline";
  current: boolean;
  status: "fresh" | "stale" | "unbuilt" | "unmatched";
  source_path?: string;
  /** False where a later review by the same reviewer, of the same thing, took its place (chartbook.audit.in_force) */
  in_force?: boolean;
  /** Why it is out of date, where there is more to say than that: which scores of a model changed, or that it was recorded before 0.9.0 */
  why?: string;
  fields: Record<string, any>;
}

export interface Rec {
  kind: Kind;
  id: string;
  key: string;
  name: string;
  description?: string;
  pipeline?: string;
  tags?: string[];
  location?: { kind: string; data_format?: string; path?: string; body_path?: string; provenance_path?: string; modified_at?: string; sql?: string; backend?: string; source?: string };
  snapshots?: Snapshot[];
  body?: string;
  body_cb_links?: Record<string, CbLink>;
  /** A .md table's cb: links, resolved as a write-up's are */
  md_cb_links?: Record<string, CbLink>;
  spec_hash?: string;
  values?: Record<string, any>;
  table?: {
    key_col: string;
    /** The key columns, in order: a row's part is their values joined by "/" */
    key_cols?: string[];
    columns: string[];
    units?: Record<string, string>;
    bounds?: Record<string, string>;
    rows: Record<string, any>[];
    row_count?: number;
    /** How many columns the table has: more than `columns` names when `columns_truncated` (the index keeps so many) */
    column_count?: number;
    columns_truncated?: boolean;
    truncated?: boolean;
  };
  verified_by?: { tool: string; target?: string; file?: string; theorem?: string; run?: string; note?: string; timeout?: number }[];
  reviews?: ReviewRecord[];
  /** How its reviews stand, where its pipeline records a review of anything and the site shows reviews: what its badge says */
  review?: ReviewStanding;
  /** Of a note: how this project's own reviews stand of each claim and table of a dependency that it cites and that has no page here, by its ID */
  cited_reviews?: Record<string, ReviewStanding>;
  provenance?: Record<string, any>;
  docs_text?: string | null;
  /** What the write-up's relative links and pictures became in this site, by the link as written */
  docs_links?: Record<string, string>;
  /** Why a chart's own file is not shown though it was found: "svg" from a store, or "scripts" its frame does not run (exhibit.withheldWords) */
  withheld?: string;
  /** Resolved internal cb: cross-links for this write-up */
  cb_links?: Record<string, CbLink>;
  /** Each `![caption](cb:...)` of the write-up the site has a record of: drawn in place when `block` */
  cb_embeds?: Record<string, CbEmbed>;
  /** The same, of a claim's body */
  body_cb_embeds?: Record<string, CbEmbed>;
  /** The same, per pipeline site page */
  page_cb_embeds?: Record<string, Record<string, CbEmbed>>;
  /** A table's .tex file, read by chartbook.texir: drawn here, never as TeX */
  tex?: TexTable;
  /** What a chart's or table's display file is: shown from `file` (html, image, pdf), its IR (tex), its text (md, `md_text`), or its data */
  file_kind?: "html" | "image" | "pdf" | "tex" | "md" | "csv" | "toml" | "json";
  /** A .md table's text, rendered as Markdown by the safe renderer */
  md_text?: string;
  /** A table's preview (its preview_path), copied into the site: shown when nothing else draws it */
  preview_file?: string;
  preview_kind?: "html" | "image" | "pdf";
  /** Resolved internal cb: cross-links per pipeline site page */
  page_cb_links?: Record<string, Record<string, CbLink>>;
  /** Assets or site pages linking to this record via cb: links */
  cited_by?: string[];
  /** Of a chart that ChartBook drew (chartbook.textcharts): its points have addresses, chartPoint.ts */
  points?: boolean;
  /** Of a claim: how many numbers in its words link to the value they are, which the check holds them to */
  numbers_cited?: number;
  /** Of a chart written as text (chartbook.chartwords): its lines, the labels of its shaded bands, and the names its figure has for the lines */
  lines?: ChartLine[];
  bands?: string[];
  traces?: string[];
  pivot?: { on: string; values: string };
  y_scale?: "log";
  /** The files, folders and globs that its `code` names, and its project's; each with its address at the snapshot's commit, where that is known (chartbook.code.shown) */
  code?: { path: string; href?: string }[];
  /** Of a chart: the note under it */
  caption?: string;
  /** Of a chart: the line that says where its data are from, whole, or "" (chartbook.provenance.sources_line) */
  sources_line?: string;
  links_out?: string[];
  /** Per-column series metadata (description, unit, bounds, range) */
  series_meta?: Record<string, { description?: string; unit?: string; units?: string; bounds?: string; range?: { min?: number; max?: number } }>;
  /** Whether a Plotly HTML chart loads a script that is not in it: from the web, or from a file beside it. A stored chart's frame runs none */
  external_script?: boolean;
  /** Of a Plotly chart that loads a script from a file: "beside" where the site has it, "missing" where it was not there */
  loads?: "beside" | "missing";
  /** A dataset's columns as small lines, by the column's name */
  sparks?: Record<string, number[]>;
  /** A dataframe's file, copied into the site (enable_data_download) */
  download?: { href: string; format: string; size_bytes: number };
  /** A files asset that is one document (a PDF, a Word or Excel file), copied into the site: its page opens or downloads it */
  document?: { href: string; name: string; size_bytes: number };
  /** A model's versions, newest first */
  versions?: ModelVersion[];
  /** A notebook's markdown, for the search */
  search_text?: string;
  content_hash?: string;
  size_bytes?: number;
  inputs?: string[];
  [k: string]: any;
}

export interface Site {
  mode: "catalog" | "pipeline";
  name: string;
  /** Optional URL to the full catalog, configured via [site] catalog_url */
  catalog_url?: string | null;
  /** A site laid out from a store (someone else's files): raw HTML is never inserted, only shown in a sandbox. */
  untrusted?: boolean;
  generated_at: string;
  generator: { name: string; version: string };
  /** In a catalog: the maintainer its own catalog.toml names; empty where it names none */
  maintainer?: string;
  catalog: { name: string; pipelines: string[]; policy?: any; stores?: any[] } | null;
  stores: any[];
  /** In a catalog: each pipeline's recent commits, read where this machine's settings said (chartbook.recent). */
  recent?: Recent | null;
  /** In a catalog: each pipeline's and asset's fields the policy requires and it lacks. */
  diagnostics?: { required: Record<string, string[]>; rows: DiagnosticRow[] } | null;
  /** From the manifest the site is built from ([project] logo, favicon, accent_color); never from a store. */
  brand?: { logo?: string; favicon?: string; accent?: string; series?: string[]; series_dark?: string[] } | null;
  /** Which of the shell's looks: the settings' [site] theme (index.css); mono when the writer gives none. */
  look?: string;
  /** False where the site shows no reviews (show_reviews = false): then nothing says of an asset that it has none. */
  reviews_shown?: boolean;
  /** Whether the writer put stamp.js beside site.js: when the site was made, which an open page reads to see that it was built again */
  stamped?: boolean;
  records: Rec[];
}

export interface DiagnosticRow {
  type: string;
  pipeline: string;
  /** The pipeline's ID, or the asset's name in its pipeline */
  identifier: string;
  missing: string[];
  /** The record's key, when the site has it */
  key?: string;
}

export interface Commit {
  commit: string;
  /** UTC, YYYY-MM-DDTHH:MM:SSZ */
  at: string;
  subject: string;
}

export interface Recent {
  /** The window the page opens with, and how many pipelines "last worked on" lists */
  days: number;
  count: number;
  /** What this machine's settings asked for: "snapshots" when git was not to be read at all */
  source?: "local" | "remote" | "snapshots";
  pipelines: Record<string, { source: "local" | "remote" | "snapshots"; repository: string; commits: Commit[] }>;
}

declare global {
  interface Window {
    __CHARTBOOK__: Site;
    __cb_load: (key: string, payload: unknown) => void;
    Plotly: any;
  }
}

export const site: Site = window.__CHARTBOOK__;
/** The commit this whole site is of, where a catalog keeps it as an earlier snapshot's (chartbook.versions writes it in the line at the top). */
export const earlierCommit = document.querySelector<HTMLElement>("[data-earlier]")?.dataset.earlier;
/** Whether a later snapshot was made at that commit: the commit names the later one, and nothing written in a project names this. */
export const earlierRemade = document.querySelector<HTMLElement>("[data-earlier]")?.dataset.remade !== undefined;
/** What the newest snapshots hold: every list, count, search and drawing. What a pipeline no longer has keeps its page, by its address. */
export const records = site.records.filter((r) => !isGone(r));
export const byId = new Map(site.records.map((r) => [r.id, r]));
export const byKey = new Map(site.records.map((r) => [r.key, r]));
export const ofKind = (k: Kind) => records.filter((r) => r.kind === k);

export const pipelines = ofKind("Pipeline");
// Two of one title, as a pipeline whose ID changed is beside itself, are told apart by their IDs
const titles = new Map<string, Rec[]>();
for (const p of pipelines) titles.set(p.name, [...(titles.get(p.name) ?? []), p]);
for (const same of titles.values()) if (same.length > 1) for (const p of same) p.name = `${p.name} (${p.id})`;
export const charts = ofKind("Chart");
export const dataframes = ofKind("Dataframe");
export const models = ofKind("Model");
export const notebooks = ofKind("Notebook");
export const notes = ofKind("Note");
export const fileAssets = ofKind("File");
export const claims = ofKind("Claim");
export const tables = ofKind("Table");

/**
 * Whether a Plotly chart is drawn from its figure and not shown as its own file, which would be an empty box: its frame
 * runs no script from elsewhere in a site made from a store, nor one from a file where the site is opened from the disk.
 */
export function useNativePlot(r: Rec): boolean {
  if (!r.figure) return false;
  if (r.points) return true; // its points are marked and linked here, which a frame's are not
  if (r.loads === "missing" || (r.loads === "beside" && location.protocol === "file:")) return true;
  return Boolean(r.external_script && (site.untrusted || r.from_store));
}

/** Whether a formula is drawn in a box that it cannot leave (index.css): in a catalog, whose every write-up is from a store. */
export const boxedMath = Boolean(site.untrusted || site.mode === "catalog");
export const siteName = site.name || (site.mode === "catalog" ? site.catalog?.name : pipelines[0]?.name) || "ChartBook";

/** Each pipeline has one categorical hue everywhere it appears, and keeps it when another is added (pipelineHues.ts). */
const pipelineHues = huesOf(pipelines);
export function pipelineColor(id?: string) {
  return `var(--s${(pipelineHues.get(id ?? "") ?? hueOf(id ?? "")) + 1})`;
}

/** Whether the catalog's own catalog.toml requires any field: with no policy, what Diagnostics lists is a suggestion and no fault. */
export const hasPolicy = Object.entries(site.catalog?.policy?.required ?? {}).some(([kind, fields]) => Array.isArray(fields) && fields.some((field) => !(kind === "charts" && field === "depends_on")));

/** What a row of Diagnostics lacks and must have: with no policy, a chart's `depends_on`, the data it is drawn from, and nothing else. */
export const mustHave = (row: DiagnosticRow): string[] => (hasPolicy ? row.missing : row.missing.filter((field) => row.type === "chart" && field === "depends_on"));

export const pipelineOf = (r: Rec) => byId.get(r.pipeline ?? "") ?? (r.kind === "Pipeline" ? r : undefined);
export const shortName = (id: string) => id.split(":").pop()!.split("/").pop()!;
/** A pipeline's name in a route: its ID with "/" as "--", as the writer and the versions folder name it. */
export const pipeKey = (id: string) => id.split(":")[0].split("/").join("--");

const SEGMENT: Record<string, string> = { Chart: "chart", Dataframe: "data", Model: "model", Notebook: "notebook", Note: "note", File: "file", Claim: "claim", Table: "table" };

/** The route of a record's page. */
export function linkOf(r: Rec): { to: string; params: Record<string, string> } {
  if (r.kind === "NoteCollection" && r.lead) return linkOf(r.lead);
  if (r.kind === "Pipeline") return { to: "/p/$pipe", params: { pipe: r.key } };
  return {
    to: `/p/$pipe/${SEGMENT[r.kind]}/$name`,
    params: { pipe: pipeKey(r.id), name: shortName(r.id) },
  };
}
export function recordAt(pipe: string, name: string, kind: Kind) {
  return site.records.find((r) => r.kind === kind && pipeKey(r.id) === pipe && shortName(r.id) === name);
}

// ---- lineage --------------------------------------------------------------

/** What reads each record: charts and models that name it as an input. */
export const usedBy = new Map<string, Rec[]>();
for (const r of records) {
  for (const i of r.inputs ?? []) {
    if (!usedBy.has(i)) usedBy.set(i, []);
    usedBy.get(i)!.push(r);
  }
}
// each pipeline's assets, grouped once: the records do not change while the page is open
const assetsByPipeline = new Map<string, Rec[]>();
for (const r of site.records) {
  if (typeof r.pipeline !== "string") continue;
  const list = assetsByPipeline.get(r.pipeline);
  if (list) list.push(r);
  else assetsByPipeline.set(r.pipeline, [r]);
}
export const assetsOf = (p: Rec): Rec[] => (assetsByPipeline.get(p.id) ?? []).filter((r) => !isGone(r));
/** What a pipeline made once and its newest snapshot does not have: its pages stay, and its Snapshots tab leads to them. */
export const goneOf = (p: Rec): Rec[] => (assetsByPipeline.get(p.id) ?? []).filter(isGone);

/**
 * What changed in each of a pipeline's snapshots, by the snapshot's name: each asset once, with its own entry for that
 * snapshot and for the one before. One that a snapshot no longer has, and the one before had, is among them.
 */
export function changedIn(p: Rec): Map<string, { r: Rec; now: Snapshot; before?: Snapshot }[]> {
  const found = new Map<string, { r: Rec; now: Snapshot; before?: Snapshot }[]>();
  for (const r of assetsByPipeline.get(p.id) ?? [])
    (r.snapshots ?? []).forEach((now, i, all) => {
      const before: Snapshot | undefined = all[i + 1];
      if (!now.changed && !(now.present === false && before && before.present !== false)) return;
      const list = found.get(now.name) ?? [];
      if (!list.some((x) => x.r === r)) list.push({ r, now, before });
      found.set(now.name, list);
    });
  return found;
}

let feed: { pipeline: Rec; snap: Snapshot; changed: Rec[] }[] | undefined;

/** Every snapshot of every pipeline, newest first: the catalog's activity. Made once, by one pass over each pipeline's assets. */
export function activity() {
  if (feed) return feed;
  const out: { pipeline: Rec; snap: Snapshot; changed: Rec[] }[] = [];
  for (const p of pipelines) {
    const changedIn = new Map<string, Rec[]>();
    // what the pipeline no longer has too: its older snapshots changed it
    for (const a of assetsByPipeline.get(p.id) ?? [])
      for (const x of a.snapshots ?? [])
        if (x.changed) {
          const list = changedIn.get(x.name) ?? [];
          if (list[list.length - 1] !== a) list.push(a); // an asset once per snapshot, however often it is listed
          changedIn.set(x.name, list);
        }
    for (const s of p.snapshots ?? []) out.push({ pipeline: p, snap: s, changed: changedIn.get(s.name) ?? [] });
  }
  feed = out.sort((a, b) => b.snap.made_at.localeCompare(a.snap.made_at));
  return feed;
}

export const allSnapshots = pipelines.flatMap((p) => p.snapshots ?? []);
export const newestSnapshot = allSnapshots.map((s) => s.made_at).sort().pop();

// ---- lazily loaded files ---------------------------------------------------

const waiting = new Map<string, ((v: any) => void)[]>();
const asking = new Map<string, Promise<any>>();
const loaded = new Map<string, any>();
window.__cb_load = (key, payload) => {
  loaded.set(key, payload);
  for (const f of waiting.get(key) ?? []) f(payload);
  waiting.delete(key);
};

export function loadScript(src: string) {
  return new Promise<void>((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error(`Could not load ${src}`));
    document.head.appendChild(s);
  });
}

/** A chart's figure or a notebook's cells, loaded once, by a classic script (file:// works). */
export function loadData<T>(kind: "chart" | "notebook", key: string): Promise<T> {
  const k = `${kind}:${key}`;
  if (loaded.has(k)) return Promise.resolve(loaded.get(k));
  const asked = asking.get(k);
  if (asked) return asked;
  const answer = new Promise<T>((resolve, reject) => {
    waiting.set(k, [resolve]);
    loadScript(`./data/${kind}s/${key}.js`).catch((e) => {
      // Forgotten, so that the next visit asks again, and says so again: it waited for ever
      waiting.delete(k);
      asking.delete(k);
      reject(e);
    });
  });
  asking.set(k, answer);
  return answer;
}

let plotly: Promise<any> | null = null;
export function loadPlotly() {
  plotly ??= loadScript("./vendor/plotly.min.js").then(
    () => window.Plotly,
    (e) => {
      plotly = null;
      throw e;
    },
  );
  return plotly;
}

// ---- formatting -------------------------------------------------------------

const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
export function ago(iso?: string) {
  if (!iso) return "";
  const s = (new Date(iso).getTime() - Date.now()) / 1000;
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60],
  ];
  for (const [u, n] of units) if (Math.abs(s) >= n) return rtf.format(Math.round(s / n), u);
  return "just now";
}
export const fmtDate = (iso?: string, opts: Intl.DateTimeFormatOptions = { year: "numeric", month: "short", day: "numeric" }) =>
  iso ? localDate(iso).toLocaleDateString("en-US", opts) : "";
/** A date in the data, which is one day wherever it is read; `fmtDate` is for when something was done. */
export const fmtDataDate = (iso?: string, opts?: Intl.DateTimeFormatOptions) => fmtDate(iso && dayOf(iso), opts);
export const fmtDateTime = (iso?: string) =>
  iso ? new Date(iso).toLocaleString("en-US", { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";
export function fmtBytes(n?: number) {
  if (n == null) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) (n /= 1024), i++;
  return `${n < 10 && i ? n.toFixed(1) : Math.round(n)} ${u[i]}`;
}
export const fmtInt = (n?: number) => (n == null ? "" : n.toLocaleString("en-US"));

/** What a table is drawn from, in a word: its .tex, its file, its values or its rows. */
export function tableMeta(t: Rec): string {
  if (t.tex) return ".tex"; // its rows are drawn ones: headers, panels and notes among them
  if (t.table) return counted(t.table.row_count ?? t.table.rows.length, "row");
  if (t.values && Object.keys(t.values).length) return counted(Object.keys(t.values).length, "value");
  const ext = (t.location?.path ?? "").split(".").pop();
  return ext ? `.${ext}` : "";
}

export const shortHash = (h?: string) => (h ? h.replace("sha256:", "").slice(0, 10) : "");
export const titleCase = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

/**
 * The rows *d* had when *r* was made from it. In a catalog *d* is shown as its newest snapshot has it, and *r*
 * read the one its lockfile pins: where the two differ, the count is the pinned one's.
 */
export function rowsRead(r: Rec, d: Rec): string | undefined {
  const pin = own(r.pinned_inputs as Record<string, unknown> | undefined, d.id);
  if (!readEarlier(r, d)) return d.row_count != null ? counted(d.row_count, "row") : undefined;
  const then = (d.snapshots ?? []).find((s) => s.content_hash === pin);
  return then?.row_count != null ? `${counted(then.row_count, "row")}, in an earlier snapshot` : "an earlier snapshot";
}

/** Whether *r* was made from an earlier content of *d* than the one the site shows: its lockfile pins another. */
export function readEarlier(r: Rec, d: Rec): boolean {
  const pin = own(r.pinned_inputs as Record<string, unknown> | undefined, d.id);
  return typeof pin === "string" && Boolean(d.content_hash) && pin !== d.content_hash;
}
