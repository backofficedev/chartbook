// What a line of a snapshot says changed in it: on a Snapshots tab and in the catalog's Activity.
import { own } from "./own.ts";
import { counted } from "./text.ts";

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

type Grew = { present?: boolean; row_count?: number; last?: string };

/**
 * How a dataframe grew since the snapshot before: "66 more rows, through Dec 31, 2025". Empty where it did not, or
 * where either snapshot does not say how many rows it has. `chartbook snapshot` says "new rows" and that the earlier
 * ones are unchanged, which a site does not know: only their number and their last date are in its data.
 *
 * @param day Writes the last date, which is said where it moved.
 */
export function grownWords(now: Grew, before: Grew | undefined, day: (iso: string) => string): string {
  if (now.present === false || !before || before.present === false || now.row_count == null || before.row_count == null) return "";
  const more = now.row_count - before.row_count;
  if (more <= 0) return "";
  return `${counted(more, "more row")}${now.last && now.last !== before.last ? `, through ${day(now.last)}` : ""}`;
}

/** An asset's line with how its data grew in it, in place of the words that say only that it did. */
export function changeWordsGrown(s: Said, oldest: boolean, grown: string): string {
  const said = changeWords(s, oldest);
  if (!grown || !s.words) return said;
  return [grown, ...s.words.split("; ").filter((w) => w !== "data changed" && w !== "data reaches further")].join("; ");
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

/** Where a dependency is pinned; nothing where no commit is known, as before the first `chartbook run`. */
export function pinWords(location: { commit?: unknown } | undefined): string {
  return typeof location?.commit === "string" && location.commit ? `pinned at ${location.commit.slice(0, 7)}` : "";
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

const APPROVES = /^(approved?|accept(ed)?|pass(ed)?|verified|confirmed|checked|replicated|reproduced|cleared|signed off|ok(ay)?|lgtm)( |$)/;
const REFUSES = /^(reject(ed)?|refus(e|ed)|fail(ed)?|disapproved?|denied|refuted|wrong|incorrect|not (approved|accepted|verified|cleared))( |$)/;
const ASKS = /^((minor |major |more |some )?(changes?|revisions?|corrections?|work)( (requested|required|needed))?|request(ed|s)? changes|needs .*|revise( .*)?|approved with (changes|conditions|comments).*|conditional(ly)?.*|questioned|disputed|on hold)$/;

/**
 * What a verdict amounts to, by its words: an approval (good), changes asked for (warn), a refusal (bad), or none of
 * these. A verdict is the reviewer's own word: one this does not know has no colour, never the approval's.
 */
export function verdictTone(verdict: string | undefined): "good" | "warn" | "bad" | "neutral" {
  const said = (verdict ?? "").toLowerCase().replace(/[_\s-]+/g, " ").trim();
  if (ASKS.test(said)) return "warn";
  if (REFUSES.test(said)) return "bad";
  return APPROVES.test(said) ? "good" : "neutral";
}

type Reviewed = { scope?: string; current?: boolean; fields?: Record<string, any> };

/** The newest review of a record that gives a verdict, of reviews that come newest first (reviews.py newest_first): a review of another whole pipeline is not of this record. */
export function latestVerdict(reviews: Reviewed[] | undefined) {
  const said = (r: Reviewed, k: string) => {
    const v = own(r.fields, k);
    return typeof v === "string" && v.trim() ? v : undefined;
  };
  const last = (reviews ?? []).find((r) => r.scope !== "pipeline" && said(r, "verdict"));
  return last && { verdict: said(last, "verdict")!, tone: verdictTone(said(last, "verdict")), reviewer: said(last, "reviewer"), at: said(last, "reviewed_at"), current: Boolean(last.current) };
}

/** The commit a review of a whole dependency is of: its target is "commit:<hash>@<the snapshot's time>". */
export function reviewedCommit(targetHash: string | undefined): string | undefined {
  return /^commit:([0-9a-f]{7,40})/.exec(targetHash ?? "")?.[1].slice(0, 7);
}

/** What the reviews of a record come to, in the states a review has: the best of them, and "none" where there is no review. */
export type ReviewState = "current" | "stale" | "unbuilt" | "unmatched" | "none";

type Stated = Reviewed & { status?: string };

/**
 * The state of a record's reviews, for a badge beside its title and on a list's row. A record with a review of the
 * version shown is "current", whatever older reviews it has; with none of those, "stale" where a review is of another
 * version, else as the review itself says (unbuilt, unmatched). A review of a whole other pipeline is not of this record.
 * Green only for an approval: where the newest verdict is anything else, the badge has no colour and the verdict's own
 * badge beside it has (LatestVerdict).
 */
export function reviewState(reviews: Stated[] | undefined): { state: ReviewState; words: string; tone: "good" | "warn" | "neutral"; current: number; total: number } {
  const own = (reviews ?? []).filter((r) => r.scope !== "pipeline");
  const current = own.filter((r) => r.current).length;
  const total = own.length;
  if (!total) return { state: "none", words: "Not reviewed", tone: "neutral", current, total };
  if (current) return { state: "current", words: "Reviewed · current", tone: latestVerdict(own)?.tone === "good" ? "good" : "neutral", current, total };
  const said = own.map((r) => reviewStatusLabel(r));
  if (said.includes("stale")) return { state: "stale", words: "Review out of date", tone: "warn", current, total };
  const state = said.includes("unbuilt") ? "unbuilt" : "unmatched";
  return { state, words: `Review · ${state}`, tone: "neutral", current, total };
}

/** What a review badge's tooltip says: how many reviews, and of what; on a page made from a snapshot, as that snapshot has them. */
export function reviewStateTitle(s: { state: ReviewState; current: number; total: number }, fromSnapshot: boolean): string {
  const asOf = fromSnapshot ? ", as of the snapshot shown here" : "";
  if (s.state === "none") return fromSnapshot ? "The snapshot shown here records no review of this" : "No review of this is recorded";
  if (s.state === "current") return `${s.current} of ${counted(s.total, "review")} ${s.current === 1 ? "is" : "are"} of this version${asOf}`;
  if (s.state === "stale") return `${s.total === 1 ? "Its review is" : `Its ${s.total} reviews are`} of an earlier version${asOf}`;
  if (s.state === "unbuilt") return `Reviewed, and this has no hash to compare the review with${asOf}`;
  return `Its review names something that is not here${asOf}`;
}

/**
 * Of *recs*, for each of *kinds*: how many there are and how many have a current review (reviewState), and then
 * those with none: not reviewed, or reviewed only as an earlier version. What a catalog's Diagnostics page says.
 */
export function reviewCoverage<T extends { kind: string; reviews?: Stated[] }>(recs: T[], kinds: string[]): { counts: { kind: string; total: number; current: number }[]; without: T[] } {
  const reviewed = (r: T) => reviewState(r.reviews).state === "current";
  const counts = kinds.map((kind) => {
    const of = recs.filter((r) => r.kind === kind);
    return { kind, total: of.length, current: of.filter(reviewed).length };
  });
  return { counts, without: kinds.flatMap((kind) => recs.filter((r) => r.kind === kind && !reviewed(r))) };
}
