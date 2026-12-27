import { byId, fmtDate, fmtDateTime, shortHash, type ReviewRecord } from "../data";
import { reviewedCommit, reviewStatusLabel, verdictWords } from "../snapshotWords";
import { Badge, Card, RecLink, SectionTitle } from "./ui";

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

/** The fields a review's line says in its own words; any other is listed under them by its name. */
const SAID = new Set(["reviewer", "role", "verdict", "reviewed_at", "reviewer_type", "notes", "comment"]);

/** What a review is of: a value, a definition, or a whole other pipeline at one commit. */
function Of({ rev }: { rev: ReviewRecord }) {
  if (rev.scope !== "pipeline") return <span className="text-ink-3"> · {rev.scope}</span>;
  const whole = byId.get(rev.asset);
  const commit = reviewedCommit(rev.target_hash);
  return (
    <span className="text-ink-3">
      {" "}· the whole of {whole ? <RecLink r={whole} className="text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink" /> : <span className="font-mono text-[12px] [overflow-wrap:anywhere]">{rev.asset}</span>}
      {commit && <> at <span className="font-mono text-[12px]">{commit}</span></>}
    </span>
  );
}

/** A record's reviews, newest first. On a phone each is a short stack; from there up, a row of a table. */
export function ReviewTimeline({ reviews }: { reviews?: ReviewRecord[] }) {
  if (!reviews || reviews.length === 0) return null;
  const freshCount = reviews.filter((rv) => rv.current).length;
  return (
    <section>
      <SectionTitle aside={`${freshCount} of ${reviews.length} current`}>Reviews</SectionTitle>
      <Card className="overflow-hidden">
        <table className="block w-full text-[13.5px] sm:table">
          <thead className="hidden sm:table-header-group">
            <tr className="border-b border-line text-left text-[12px] text-ink-3">
              <th className="px-5 py-3 font-medium">Reviewer</th>
              <th className="w-full px-3 py-3 font-medium">Review</th>
              <th className="px-3 py-3 font-medium">Status</th>
              <th className="px-5 py-3 text-right font-medium">Reviewed</th>
            </tr>
          </thead>
          <tbody className="block divide-y divide-line sm:table-row-group">
            {reviews.map((rev) => {
              const f = rev.fields ?? {};
              const said = (k: string) => fmtReviewField(f[k]) || undefined;
              const reviewedAt = said("reviewed_at");
              const isDate = reviewedAt ? !Number.isNaN(Date.parse(reviewedAt)) : false;
              const extra = Object.entries(f).filter(([k, v]) => !SAID.has(k) && v != null);
              const meta = [said("role"), said("reviewer_type")].filter(Boolean).join(" · ");
              return (
                <tr key={rev.id} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-2 px-5 py-4 align-top sm:table-row sm:p-0">
                  <td className="p-0 sm:px-5 sm:py-3.5">
                    <div className="font-medium text-ink [overflow-wrap:anywhere] sm:min-w-24">{said("reviewer") ?? "Reviewer"}</div>
                    {meta && <div className="mt-0.5 text-[12px] text-ink-3">{meta}</div>}
                  </td>
                  <td className="order-3 col-span-2 min-w-0 p-0 sm:px-3 sm:py-3.5">
                    <div className="text-ink">
                      <span className="font-medium">{verdictWords(said("verdict"))}</span>
                      <Of rev={rev} />
                    </div>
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
                    <Badge tone={rev.current ? "good" : rev.status === "unbuilt" ? "neutral" : "warn"}>{reviewStatusLabel(rev)}</Badge>
                  </td>
                  <td className="order-4 col-span-2 flex items-baseline gap-3 whitespace-nowrap p-0 sm:table-cell sm:px-5 sm:py-3.5 sm:text-right">
                    {reviewedAt && (
                      <div className="tnum text-ink-2 max-sm:text-[12.5px]" title={isDate ? fmtDateTime(reviewedAt) : reviewedAt}>
                        {isDate ? fmtDate(reviewedAt) : reviewedAt}
                      </div>
                    )}
                    {rev.target_hash && rev.scope !== "pipeline" && (
                      <div className="font-mono text-[11.5px] text-ink-3 sm:mt-0.5" title={rev.target_hash}>
                        {shortHash(rev.target_hash)}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>
    </section>
  );
}
