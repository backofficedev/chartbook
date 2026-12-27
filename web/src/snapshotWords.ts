// What a line of a snapshot says changed in it: on a Snapshots tab and in the catalog's Activity.

type Said = { changes?: string | number; words?: string; present?: boolean; no_index?: string; details?: boolean };

/**
 * What a snapshot changed, in words. Only the oldest snapshot listed is the first: a later one with nothing said
 * of its changes is one the build could not compare with the one before (its index was not recorded, or could not
 * be read), as the Sphinx catalog says it. An asset's line for a snapshot that does not hold it says so.
 *
 * @param oldest Whether this is the oldest snapshot listed.
 */
export function changeWords(s: Said, oldest: boolean): string {
  if (s.present === false) return "Not in this snapshot.";
  if (s.no_index) return `Its index ${s.no_index}.`;
  if (s.words) return s.words;
  if (typeof s.changes === "string") return s.changes.split("\n")[0];
  if (typeof s.changes === "number") return s.changes ? `${s.changes} changed` : s.details ? "Only the pipeline's own details changed." : "Nothing changed.";
  return oldest ? "First snapshot in this store" : "Not compared with the snapshot before.";
}

/**
 * A pipeline's snapshot on the catalog's Activity: the assets that changed in it, by name, where any did. A
 * snapshot whose changes are elsewhere (the pipeline's own record, a note, an asset removed) is said as its
 * Snapshots tab says it, and is not "first" for having no asset changed.
 */
export function activityWords(s: Said, changed: string[], oldest: boolean): string {
  if (changed.length) return `Changed: ${changed.join(", ")}`;
  return changeWords(s, oldest);
}

/**
 * A review's badge, in the words `chartbook audit` uses: current, stale (a review of another hash),
 * unbuilt, or unmatched (its asset is not here). The Sphinx site says the same (reviews_section).
 */
export function reviewStatusLabel(rev: { current?: boolean; status?: string }): string {
  if (rev.current) return "current";
  if (rev.status === "unbuilt" || rev.status === "unmatched") return rev.status;
  return "stale";
}

/** A review's verdict as words: "changes_requested" is "Changes requested". */
export function verdictWords(verdict: string | undefined): string {
  const said = (verdict ?? "").replace(/_/g, " ").trim();
  return said ? said.charAt(0).toUpperCase() + said.slice(1) : "Reviewed";
}

/** The commit a review of a whole dependency is of: its target is "commit:<hash>@<the snapshot's time>". */
export function reviewedCommit(targetHash: string | undefined): string | undefined {
  return /^commit:([0-9a-f]{7,40})/.exec(targetHash ?? "")?.[1].slice(0, 7);
}
