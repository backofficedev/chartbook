import { own } from "../own";
import { dotted } from "../text";
import { byId, fmtDate, fmtDateTime, site, type Rec, type ReviewRecord } from "../data";
import { Check, CircleAlert, CircleX, MessageSquare } from "lucide-react";
import type { ReactNode } from "react";
import { latestVerdict, reviewedCommit, reviewStatusLabel, reviewTitle, reviewWords, standingCounts, verdictTone, verdictWords } from "../snapshotWords";
import { counted } from "../text";
import { Badge, Card, RecLink, SectionTitle, type Tone } from "./ui";

const VERDICT_ICON: Record<string, ReactNode> = {
  good: <Check aria-hidden className="size-3" />,
  warn: <CircleAlert aria-hidden className="size-3" />,
  bad: <CircleX aria-hidden className="size-3" />,
  neutral: <MessageSquare aria-hidden className="size-3" />,
};

/** What a reviewer said, by its words, a mark and a colour: an approval, a request, a refusal, or anything else. */
function Verdict({ verdict, children }: { verdict: string | undefined; children?: ReactNode }) {
  const tone: Tone = verdictTone(verdict);
  return (
    <Badge tone={tone} icon={VERDICT_ICON[tone]}>
      {verdictWords(verdict)}
      {children}
    </Badge>
  );
}

/** For the line under a page's title: the newest review's verdict when it is not an approval, with whose and when. A click goes to the reviews. */
export function LatestVerdict({ reviews, brief = false }: { reviews?: ReviewRecord[]; brief?: boolean }) {
  const last = latestVerdict(reviews);
  if (!last || last.tone === "good") return null;
  // on a list's row, which is a link already: the verdict alone
  if (brief) return <Verdict verdict={last.verdict} />;
  return (
    <button type="button" data-print="" title="The newest review of this" onClick={() => document.getElementById("reviews")?.scrollIntoView({ block: "start" })} className="rounded-md">
      <Verdict verdict={last.verdict}>
        {last.reviewer && ` by ${last.reviewer}`}
        {last.at && !Number.isNaN(Date.parse(last.at)) && `, ${fmtDate(last.at)}`}
        {!last.current && " (of an earlier version)"}
      </Verdict>
    </button>
  );
}

/** The kinds whose page and row say whether they were reviewed: what a number rests on, and what is made of it. Any other says so only where it has a review. */
const REVIEWED_KINDS = new Set(["Claim", "Table", "Model", "Chart", "Dataframe"]);

const STANDING_ICON: Record<string, ReactNode> = {
  reviewed: <Check aria-hidden className="size-3" />,
  out_of_date: <CircleAlert aria-hidden className="size-3" />,
  not_approved: <CircleAlert aria-hidden className="size-3" />,
};

/**
 * How the reviews of *r* stand, as a small badge: beside a page's title, where it goes to the reviews below (*toReviews*
 * first opens the tab they are on), and on a row of a list. It says what the writer said in `review`, by the rule
 * `chartbook audit` marks its lines by, and judges nothing itself. Nothing where the writer said nothing: the site
 * shows no reviews of *r*'s pipeline, or that pipeline records no review of anything, and "Not reviewed" on each of
 * its pages would read as a reproach. A catalog's page is of a snapshot, and its tooltip says so.
 */
export function ReviewBadge({ r, row = false, toReviews }: { r: Rec; row?: boolean; toReviews?: () => void }) {
  const s = reviewWords(r.review);
  if (!s || !r.review || (s.state === "none" && !REVIEWED_KINDS.has(r.kind))) return null;
  const title = reviewTitle(r.review, site.mode === "catalog" || Boolean(r.from_store));
  const badge = (
    <Badge tone={s.tone} icon={own(STANDING_ICON, s.state)}>
      {s.words}
    </Badge>
  );
  if (row || s.state === "none")
    return (
      <span data-review={s.state} title={title} className="inline-flex shrink-0">
        {badge}
      </span>
    );
  const go = () => {
    toReviews?.();
    // after the tab that has them is drawn
    requestAnimationFrame(() => document.getElementById("reviews")?.scrollIntoView({ block: "start" }));
  };
  return (
    <button type="button" data-print="" data-review={s.state} title={`${title}. To the reviews`} onClick={go} className="rounded-md">
      {badge}
    </button>
  );
}

/**
 * One quiet line under a page's title: of the claims and tables the page gathers, how many are reviewed, how many
 * have a review out of date, how many are not approved and how many nobody reviewed, by the writer's word of each
 * (a record's `review`). Each count goes to the list (*to*, with the state). Nothing where none of them says how its
 * reviews stand: their pipelines record no review, or the site shows none.
 *
 * @param states One for each thing counted: its `review.state`, or undefined where its record has no `review`.
 * @param lead What is counted, before the counts: written by how many there are, those with no state among them.
 */
export function StandingLine({ states, lead, to }: { states: (string | undefined)[]; lead: (counted: number) => string; to: (state: string) => void }) {
  const counts = standingCounts(states);
  if (!counts.length) return null;
  const unsaid = states.filter((s) => s === undefined).length;
  return (
    <p data-standing-line="" className="basis-full text-[13px] leading-relaxed text-ink-3">
      {lead(states.length)}{" "}
      {counts.map((c, i) => (
        <span key={c.state}>
          {i > 0 && <span aria-hidden>{" · "}</span>}
          <button type="button" data-print="" data-standing={c.state} onClick={() => to(c.state)} className="rounded-sm text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
            {c.count} {c.said}
          </button>
        </span>
      ))}
      {unsaid > 0 && <span>{" · "}{unsaid} of a pipeline that records no reviews</span>}
    </p>
  );
}

function fmtReviewField(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  if (Array.isArray(v)) return v.map(fmtReviewField).join(", ");
  try {
    return JSON.stringify(v);
  } catch {
    return String(v);
  }
}

function sentence(said = ""): string {
  return `${said.charAt(0).toUpperCase()}${said.slice(1)}${/[.!?]$/.test(said) ? "" : "."}`;
}

/** The fields a review's line says in its own words; any other is listed under them by its name. */
const SAID = new Set(["reviewer", "role", "verdict", "reviewed_at", "reviewer_type", "notes", "comment"]);

const HAS_NUMBERS = new Set(["Claim", "Table", "Model", "Dataframe"]);

/** What a review is of: the numbers (of what has none, the file), the definition, or a whole other pipeline at one commit. */
function Of({ rev }: { rev: ReviewRecord }) {
  if (rev.scope === "definition") return <span className="text-ink-3"> · of its definition</span>;
  if (rev.scope !== "pipeline") return <span className="text-ink-3"> · {HAS_NUMBERS.has(byId.get(rev.asset)?.kind ?? "Claim") ? "of its numbers" : "of its file"}</span>;
  const whole = byId.get(rev.asset);
  const commit = reviewedCommit(rev.target_hash);
  return (
    <span className="text-ink-3">
      {" "}· the whole of {whole ? <RecLink r={whole} className="text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink" /> : <span className="font-mono text-[12px] [overflow-wrap:anywhere]">{rev.asset}</span>}
      {commit && <> at <span className="font-mono text-[12px]">{commit}</span></>}
    </span>
  );
}

/** One review as a row: on a phone a short stack; from there up, a row of a table. */
function ReviewRow({ rev }: { rev: ReviewRecord }) {
  const f = rev.fields ?? {};
  const said = (k: string) => fmtReviewField(own(f, k)) || undefined;
  const reviewedAt = said("reviewed_at");
  const isDate = reviewedAt ? !Number.isNaN(Date.parse(reviewedAt)) : false;
  const extra = Object.entries(f).filter(([k, v]) => !SAID.has(k) && v != null);
  const meta = [said("role"), said("reviewer_type")].filter(Boolean).join(" · ");
  const earlier = rev.in_force === false;
  return (
    <tr data-review-row={reviewStatusLabel(rev)} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-2 px-5 py-4 align-top sm:table-row sm:p-0">
      <td className="p-0 sm:px-5 sm:py-3.5">
        <div className={`font-medium [overflow-wrap:anywhere] sm:min-w-24 ${earlier ? "text-ink-2" : "text-ink"}`}>{said("reviewer") ?? "Someone unnamed"}</div>
        {meta && <div className="mt-0.5 text-[12px] text-ink-3">{meta}</div>}
      </td>
      <td className="order-3 col-span-2 min-w-0 p-0 sm:w-full sm:px-3 sm:py-3.5">
        <div className="text-ink">
          <Verdict verdict={said("verdict")} />
          <Of rev={rev} />
        </div>
        {rev.why && <p className="mt-1 text-[13px] leading-snug text-ink-2 [overflow-wrap:anywhere]">{sentence(rev.why)}</p>}
        {["comment", "notes"].map((k) => said(k) && <p key={k} className="mt-1 text-[13px] leading-snug text-ink-2 [overflow-wrap:anywhere]">{said(k)}</p>)}
        {extra.length > 0 && (
          <dl className="mt-1.5 space-y-0.5 text-[12px] text-ink-2">
            {extra.map(([k, v]) => (
              <div key={k} className="flex gap-1.5">
                <dt className="shrink-0 text-ink-3">{k.replace(/_/g, " ")}:</dt>
                <dd className="min-w-0 [overflow-wrap:anywhere]">{fmtReviewField(v)}</dd>
              </div>
            ))}
          </dl>
        )}
      </td>
      <td className="order-2 whitespace-nowrap p-0 sm:px-3 sm:py-3.5">
        <Badge tone={earlier || rev.current || rev.status === "unbuilt" ? "neutral" : "warn"}>{reviewStatusLabel(rev)}</Badge>
      </td>
      <td className="order-4 col-span-2 flex items-baseline gap-3 whitespace-nowrap p-0 sm:table-cell sm:px-5 sm:py-3.5 sm:text-right">
        {reviewedAt && (
          <div className="tnum text-ink-2 max-sm:text-[12.5px]" title={isDate ? fmtDateTime(reviewedAt) : reviewedAt}>
            {isDate ? fmtDate(reviewedAt) : reviewedAt}
          </div>
        )}
      </td>
    </tr>
  );
}

function ReviewRows({ reviews, head = false }: { reviews: ReviewRecord[]; head?: boolean }) {
  return (
    <table className="block w-full text-[13.5px] sm:table">
      <thead className={head ? "hidden sm:table-header-group" : "sr-only"}>
        <tr className="border-b border-line text-left text-[12px] text-ink-3">
          <th className="px-5 py-3 font-medium">Reviewer</th>
          <th className="w-full px-3 py-3 font-medium">Review</th>
          <th className="px-3 py-3 font-medium">Status</th>
          <th className="px-5 py-3 text-right font-medium">Reviewed</th>
        </tr>
      </thead>
      <tbody className="block divide-y divide-line sm:table-row-group">
        {reviews.map((rev) => (
          <ReviewRow key={rev.id} rev={rev} />
        ))}
      </tbody>
    </table>
  );
}

/**
 * A record's reviews, newest first: those in force, which the count is of, and under them, folded away, the earlier
 * ones that a later review by the same reviewer took the place of. Which is which is the writer's word (`in_force`).
 */
export function ReviewTimeline({ reviews }: { reviews?: ReviewRecord[] }) {
  if (!reviews || reviews.length === 0) return null;
  const held = reviews.filter((rv) => rv.in_force !== false);
  const earlier = reviews.filter((rv) => rv.in_force === false);
  const last = latestVerdict(held);
  return (
    <section id="reviews" className="scroll-mt-20">
      <SectionTitle aside={dotted([last && last.tone !== "good" && `newest: ${verdictWords(last.verdict).toLowerCase()}`, `${held.filter((rv) => rv.current).length} of ${held.length} current`])}>Reviews</SectionTitle>
      <Card className="overflow-hidden">
        <ReviewRows reviews={held} head />
        {earlier.length > 0 && (
          <details data-earlier-reviews="" className="group border-t border-line">
            <summary
              title="A reviewer has one review of each thing: a later one takes the place of the earlier"
              className="cursor-pointer select-none px-5 py-3 text-[12.5px] text-ink-3 hover:text-ink-2"
            >
              Earlier: {counted(earlier.length, "review")} that a later one by the same reviewer replaced
            </summary>
            <div className="border-t border-line opacity-80">
              <ReviewRows reviews={earlier} />
            </div>
          </details>
        )}
      </Card>
    </section>
  );
}
