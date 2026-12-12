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
