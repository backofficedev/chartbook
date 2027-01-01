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

/** Whether the snapshots listed are in more than one store: a line then names its own, as `chartbook ls versions` does. */
export function severalStores(snaps?: { store?: string }[]): boolean {
  return new Set((snaps ?? []).map((s) => s.store).filter(Boolean)).size > 1;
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

/** What a pipeline's snapshot did to one of its assets: how its data grew, what of it changed, or that it is no longer made. */
export function assetChangeWords(now: Said & Grew, before: Grew | undefined, day: (iso: string) => string): string {
  if (now.present === false) return "no longer made";
  return changeWordsGrown(now, false, grownWords(now, before, day));
}

/** The changes a pipeline's snapshot counts and its site does not name: an asset that its owner keeps out of the site is one. */
export function notNamed(s: Said, named: number): string {
  const more = typeof s.changes === "number" ? s.changes - named : 0;
  if (more <= 0 || named === 0) return "";
  return `and ${more} more that this site does not show`;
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
 * A review's badge, in the words `chartbook audit` uses: current, out of date (a review of another hash),
 * not built, or not in this pipeline (its asset is not here). One that a later review by the same reviewer took the place of
 * (`in_force` false, as the writer says it) is "earlier", whatever else it is: nothing is to be done about it.
 */
export function reviewStatusLabel(rev: { current?: boolean; status?: string; in_force?: boolean }): string {
  if (rev.in_force === false) return "earlier";
  if (rev.current) return "current";
  if (rev.status === "unbuilt") return "not built";
  if (rev.status === "unmatched") return "not in this pipeline";
  return "out of date";
}

/** A review's verdict as words: "changes_requested" is "Changes requested", and any that is not one such word is as its reviewer wrote it. */
export function verdictWords(verdict: string | undefined): string {
  const given = (verdict ?? "").trim();
  const said = /^[a-z]+(_[a-z]+)+$/.test(given) ? given.replace(/_/g, " ") : given;
  return said ? said.charAt(0).toUpperCase() + said.slice(1) : "Reviewed";
}

const APPROVES = /^(approved?|accept(ed)?|pass(ed)?|verified|confirmed|checked|replicated|reproduced|cleared|signed off|ok(ay)?|lgtm)( |$)/;
const REFUSES = /^(reject(ed)?|refus(e|ed)|fail(ed)?|disapproved?|denied|refuted|wrong|incorrect|not (approved|accepted|verified|cleared))( |$)/;
const ASKS = /^((minor |major |more |some )?(changes?|revisions?|corrections?|work)( (requested|required|needed))?|request(ed|s)? changes|needs .*|revise( .*)?|approved with (changes|conditions|comments).*|conditional(ly)?.*|questioned|disputed|on hold)$/;
// After a word of approval, what takes it back, wherever it stands: a word that negates it, or one that qualifies it.
// What says that nothing is asked ("with no changes") is read first, and takes nothing back. The three are
// `_ASKS_NOTHING`, `_NEGATES` and `_QUALIFIES` in reviews.py, letter for letter; test/verdict_cases.json is one table
// of cases that this and Python are both held to (tests/test_which_verdicts_approve.py).
const ASKS_NOTHING = /(^| )(with no|without|no)( any| further| more| other)? (changes?|conditions?|comments?|revisions?|corrections?|reservations?|caveats?|exceptions?|objections?|issues?|problems?|concerns?|errors?|mistakes?|discrepanc(y|ies)|differences?|mismatch(es)?|bugs?)(?= |$)|(^| )(within (the |a )?(rounding|margin of)|standard) errors?(?= |$)/g;
const NEGATES = /(^| )(not|no|never|none|nothing|nor|neither|without|wrong(ly)?|incorrect(ly)?|false|untrue|invalid|inaccurate|mistaken|mistakes?|fail(ed|s|ing|ure)?|reject(ed|s|ion)?|refus(e|ed|al)|denied|disapproved?|refuted|errors?|bugs?|broken|flawed|bad|doubt(s|ful)?|unsure|unclear|unverified|problems?|issues?|concerns?|mismatch(es|ed)?|discrepanc(y|ies)|inconsistent|differs?|missing|withdrawn|revoked|retracted|cannot|\S+n't|cant|dont|doesnt|didnt|isnt|wasnt|wont|arent|couldnt|shouldnt|wouldnt)( |$)/;
const QUALIFIES = /(^| )(with (\S+ ){0,2}(changes?|conditions?|comments?|revisions?|corrections?|reservations?|caveats?|exceptions?)|but|pending|subject to|conditional(ly)?|provisional(ly)?|tentative(ly)?|preliminar(y|ily)|in principle|in part|partly|partially|mostly|largely|(changes?|conditions?|comments?|revisions?|corrections?) (are |is )?(requested|required|needed)|revise|to be (revised|corrected|fixed|changed)|if|once|until|unless|when|provided|providing|assuming|as long as|except|apart from|other than|however|though|although|for now|so far|needs?|must|should|please|fix|todo)( |$)/;

// What sets a comment off in a verdict, and what is a space in it (`_MARKS` and `_BLANKS` in reviews.py)
const MARKS = /[ _]-+ |[–—:;,.!()\[\]{}\"“”/|]/g;
const BLANKS = /[\s\u001c-\u001f\u0085\ufeff]/g;

/** A verdict as its words are read (`_parts` in reviews.py): small letters, one space between words, and `|` where a mark sets a comment off; a question mark is a word of its own. */
function parts(verdict: string | undefined): string {
  const said = (verdict ?? "").toLowerCase().replace(/’/g, "'").replace(/\?/g, " ? ").replace(BLANKS, " ");
  return said.replace(MARKS, " | ").replace(/[ _-]+/g, " ").replace(/^ | $/g, "");
}

/** The words alone, with no mark between them (`_words` in reviews.py). */
function unmarked(said: string): string {
  return said.replace(/[ |]+/g, " ").replace(/^ | $/g, "");
}

/** The words of a verdict that take back the approval it begins with (`taken_back_by` in reviews.py); nothing where it begins with none, or nothing does. */
export function takenBackBy(verdict: string | undefined): string | undefined {
  const said = unmarked(parts(verdict));
  if (!APPROVES.test(said)) return undefined;
  if (said.includes("?")) return "?";
  const rest = parts(verdict).replace(ASKS_NOTHING, "").replace(/[ |]+/g, " "); // a mark ends what asks for nothing: "Verified: no. Errors in table 2" says no
  const found = [NEGATES.exec(rest), QUALIFIES.exec(rest)].filter((m) => m !== null);
  return found.sort((x, y) => x.index - y.index)[0]?.[2];
}

/**
 * What a verdict amounts to, by its words: an approval (good), changes asked for or an approval taken back (warn), a
 * refusal (bad), or none of these. A verdict is the reviewer's own word: one this does not know has no colour, never
 * the approval's.
 */
export function verdictTone(verdict: string | undefined): "good" | "warn" | "bad" | "neutral" {
  const said = unmarked(parts(verdict));
  if (ASKS.test(said) || takenBackBy(verdict) !== undefined) return "warn";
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
  if (!last) return undefined;
  const sort = said(last, "reviewer_type")?.trim(); // of one that is no person, so that no name reads as a person's
  const reviewer = said(last, "reviewer") && `${said(last, "reviewer")}${sort && sort.toLowerCase() !== "human" ? ` (${sort})` : ""}`;
  return { verdict: said(last, "verdict")!, tone: verdictTone(said(last, "verdict")), reviewer, at: said(last, "reviewed_at"), current: Boolean(last.current) };
}

/** The commit a review of a whole dependency is of: its target is "commit:<hash>@<the snapshot's time>". */
export function reviewedCommit(targetHash: string | undefined): string | undefined {
  return /^commit:([0-9a-f]{7,40})/.exec(targetHash ?? "")?.[1].slice(0, 7);
}

/**
 * How a record's reviews stand, as the writer says it in the record's `review` (chartbook.audit.standing, the rule
 * `chartbook audit` marks its lines by). Nothing here judges a review: a badge only says what the writer said.
 */
export type ReviewStanding = {
  /** reviewed: they hold and approve; out_of_date: one is of an earlier version with none current in its place; not_approved: a current reviewer's last word is no approval; to_review: a rule of the policy still asks for one; none */
  state: string;
  /** What the badge says, the kinds of review with it: "Reviewed: method, text (ai)", "Out of date: text" (chartbook.audit.badge) */
  words?: string;
  /** What an audit's line says of them: who approved what, and what changed since */
  title?: string;
  /** How many reviews are in force (a reviewer's later review of one thing takes the place of the earlier), and how many of those are current */
  in_force?: number;
  current?: number;
  /** The kinds of review that hold and approve, `method` or `text`, however the others stand */
  holds?: string[];
  /** The kinds of review it takes and has none of that holds and approves: of a claim whose method alone was reviewed, `text` */
  lacks?: string[];
};

const TONES: Record<string, "good" | "warn" | "neutral"> = { reviewed: "good", out_of_date: "warn", not_approved: "warn", to_review: "neutral", none: "neutral" };

/**
 * The words and the colour of a review badge, the same beside a title and on a list's row; nothing for a state this does
 * not know. Green is for what was reviewed in every way that it is reviewed: a claim whose method alone was has the
 * words and no colour, since at a glance green says that somebody read it. Nor has one of which the policy still asks
 * for a review, whoever gave another: the audit prints a cross for it.
 */
export function reviewWords(s: ReviewStanding | undefined): { state: string; words: string; tone: "good" | "warn" | "neutral" } | undefined {
  const tone = s && own(TONES, s.state);
  return tone && s.words ? { state: s.state, words: s.words, tone: tone === "good" && s.lacks?.length ? "neutral" : tone } : undefined;
}

/** What a review badge's tooltip says: the writer's words, those of a line of the audit; on a page made from a snapshot, as that snapshot has them. */
export function reviewTitle(s: ReviewStanding, fromSnapshot: boolean): string {
  if (s.state === "none" || !s.title) return fromSnapshot ? "The snapshot shown here records no review of this" : "No review of this is recorded";
  return `${s.title.charAt(0).toUpperCase()}${s.title.slice(1)}${fromSnapshot ? ", as of the snapshot shown here" : ""}`;
}

/** The states in the order a reader is told them, each with what a count of it is followed by. */
export const STANDING_COUNTED: [string, string][] = [
  ["reviewed", "reviewed"],
  ["out_of_date", "with a review out of date"],
  ["not_approved", "not approved"],
  ["to_review", "to review"],
  ["none", "not reviewed"],
];

/** The kinds of review that a claim, a table or a model takes: its method, and of a claim its text. */
const TAKEN: Record<string, string[]> = { Claim: ["method", "text"], Table: ["method"], Model: ["method"] };

/**
 * Of *recs*, for each of *kinds* and each kind of review it takes: how many say how their reviews stand, and for how
 * many of those one of that kind holds; and then those that lack one. What a catalog's Diagnostics page says. A
 * record with no `review` is of a pipeline that records no review, or whose reviews the site does not show: it is
 * not counted.
 */
export function reviewCoverage<T extends { kind: string; review?: ReviewStanding }>(recs: T[], kinds: string[]): { counts: { kind: string; scope: string; total: number; reviewed: number }[]; without: T[] } {
  const said = recs.filter((r) => r.review);
  const holds = (r: T, scope: string) => Boolean(r.review?.holds?.includes(scope));
  const counts = kinds.flatMap((kind) => {
    const of = said.filter((r) => r.kind === kind);
    return (own(TAKEN, kind) ?? []).map((scope) => ({ kind, scope, total: of.length, reviewed: of.filter((r) => holds(r, scope)).length }));
  });
  return { counts, without: kinds.flatMap((kind) => said.filter((r) => r.kind === kind && !(own(TAKEN, kind) ?? []).every((scope) => holds(r, scope)))) };
}

/**
 * What a count of things that stand as *s* does is followed by; nothing for a state this does not know. What is
 * reviewed is counted by the kinds of review it has, in the words of its badge: a claim whose method alone was
 * approved is not a claim that was read.
 */
export function standingSaid(s: ReviewStanding | undefined): string | undefined {
  const said = STANDING_COUNTED.find(([state]) => state === s?.state)?.[1];
  return said && (s!.state === "reviewed" || s!.state === "to_review") && s!.words ? `${s!.words.charAt(0).toLowerCase()}${s!.words.slice(1)}` : said;
}

/** The length of a count's words without who approved, "(ai)": the more kinds of review, the longer. */
const kindsIn = (said: string) => said.replace(/ \([^)]*\)/g, "").length;

/** How many of *standings* are in each of the states a reader is told ({@link standingSaid}), in their order, those with none left out. */
export function standingCounts(standings: (ReviewStanding | undefined)[]): { state: string; said: string; count: number }[] {
  return STANDING_COUNTED.flatMap(([state]) => {
    const counts = new Map<string, number>();
    for (const s of standings) {
      if (s?.state !== state) continue;
      const words = standingSaid(s)!;
      counts.set(words, (counts.get(words) ?? 0) + 1);
    }
    return [...counts].sort(([a], [b]) => kindsIn(b) - kindsIn(a) || a.length - b.length).map(([words, count]) => ({ state, said: words, count }));
  });
}

/** Why a review is out of date, as a sentence. A file's path keeps its own first letter: `src/fit.py changed since.` */
export function sentence(said = ""): string {
  const path = /^[^\s:]*[./]/.test(said);
  return `${path ? said.charAt(0) : said.charAt(0).toUpperCase()}${said.slice(1)}${/[.!?]$/.test(said) ? "" : "."}`;
}
