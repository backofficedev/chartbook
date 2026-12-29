// How a table's or chart's own file is shown: kept apart from the components so that it can be tested.

/**
 * How a PDF is shown. A sandboxed frame shows no PDF in Chrome (its viewer is a plugin the sandbox blocks), so the
 * user's own site frames it with no sandbox. A site laid out from a store, or a record from one, is someone else's
 * file: it is never framed unsandboxed, and the page links it instead.
 */
export function pdfShown(siteUntrusted: boolean | undefined, fromStore: boolean | undefined): "frame" | "link" {
  return siteUntrusted || fromStore ? "link" : "frame";
}

/** An asset's title: its name, or its key when its entry gives none (a table or claim often has none). */
export function titleOf(r: { name?: unknown; id: string }): string {
  if (typeof r.name === "string" && r.name.trim()) return r.name;
  return r.id.split(":").pop()!.split("/").pop()!;
}

/** What a table record holds that draws it. */
export interface TableShown {
  tex?: unknown;
  file?: string;
  file_kind?: string;
  md_text?: string;
  preview_file?: string;
  preview_kind?: string;
}

/**
 * How a table is drawn, first that it has: its .tex IR, its own file (HTML, picture, PDF), its Markdown text (a .md
 * table), its preview; null when the site has none of these (its data, if any, is then the table).
 */
export function tableDisplayKind(r: TableShown): "tex" | "file" | "md" | "preview" | null {
  if (r.tex) return "tex";
  if (r.file && (r.file_kind === "html" || r.file_kind === "image" || r.file_kind === "pdf")) return "file";
  if (typeof r.md_text === "string" && r.md_text.trim()) return "md";
  if (r.preview_file && (r.preview_kind === "html" || r.preview_kind === "image" || r.preview_kind === "pdf")) return "preview";
  return null;
}

/** Whether a table's page has a Source tab: by its display file's kind, never its preview's (a .tex table with a picture preview has one). */
export function hasSourceTab(r: TableShown): boolean {
  return r.file_kind !== "image" && r.file_kind !== "pdf";
}

/**
 * Why a chart's own file is not on the page of a site made from a store, and what shows in its place; undefined
 * for a chart that is not withheld.
 */
export function withheldWords(r: { withheld?: string; preview_file?: string }): string | undefined {
  if (!r.withheld) return undefined;
  const why =
    r.withheld === "svg"
      ? "This chart is an SVG file, which can hold a script, so a site made from a store, or from a folder that is not trusted, does not show it."
      : "This chart is drawn by scripts that are not in its file, which a site made from a store, or from a folder that is not trusted, does not run. A file with its scripts in it is shown (from Altair: chart.save(\"x.html\", inline=True)).";
  return `${why} ${r.preview_file ? "Its preview_path is shown in its place." : "Where the chart names a preview_path (a .png), that picture is shown in its place."}`;
}
