// A catalog's "Recently worked on": which pipelines had commits in a window, and the last
// few worked on. The dates are counted here, when the page opens, so a site built a week ago
// still says "this week" of this week. Where each pipeline's commits were read (a folder on
// the builder's machine, its remote, or only its snapshots) is said on its row.
import { useMemo, useState } from "react";
import { ago, byId, fmtDateTime, pipelineColor, site, type Commit, type Rec } from "../data";
import { safeUrl } from "../safe";
import { Card, RecLink, SectionTitle } from "./ui";

const DAY = 86400000;

type Row = { pipeline: Rec; source: "local" | "remote" | "snapshots"; repository: string; commits: Commit[] };

function rows(): Row[] {
  const recent = site.recent;
  if (!recent) return [];
  const out: Row[] = [];
  for (const [id, entry] of Object.entries(recent.pipelines ?? {})) {
    const pipeline = byId.get(id);
    if (!pipeline || !Array.isArray(entry?.commits)) continue;
    const commits = entry.commits.filter((c) => typeof c?.at === "string" && !Number.isNaN(Date.parse(c.at)));
    if (commits.length) out.push({ pipeline, source: entry.source, repository: entry.repository, commits });
  }
  return out;
}

/** Where the commits of a repository are on its host's site; none for a host whose address for them is not known. */
function commitsPage(repository: string) {
  const url = safeUrl(repository);
  if (!url || !/^https:\/\/(github\.com|gitlab\.com)\//i.test(url)) return undefined;
  return url.replace(/\/+$/, "") + (/gitlab\.com/i.test(url) ? "/-/commits" : "/commits");
}

function Unit({ row, n }: { row: Row; n: number }) {
  const word = row.source === "snapshots" ? "snapshot" : "commit";
  return (
    <>
      {n} {word}
      {n === 1 ? "" : "s"}
    </>
  );
}

function Bars({ commits, days, now, color, most }: { commits: Commit[]; days: number; now: number; color: string; most: number }) {
  const buckets = Math.min(days, 30);
  const width = (days * DAY) / buckets;
  const counts = new Array(buckets).fill(0);
  for (const c of commits) {
    const back = now - Date.parse(c.at);
    if (back < 0 || back >= days * DAY) continue;
    counts[buckets - 1 - Math.floor(back / width)]++;
  }
  return (
    <div className="flex h-6 w-[120px] shrink-0 items-end gap-[2px]" aria-hidden>
      {counts.map((n, i) => {
        const end = new Date(now - (buckets - 1 - i) * width);
        return (
          <span
            key={i}
            title={`${n} by ${end.toLocaleDateString()}`}
            className="flex-1 rounded-t-[2px]"
            style={{ height: n ? `${Math.max(12, (n / most) * 100)}%` : "2px", background: n ? color : "var(--line)" }}
          />
        );
      })}
    </div>
  );
}

export function RecentWork() {
  const recent = site.recent;
  const all = useMemo(rows, []);
  const choices = useMemo(() => [...new Set([recent?.days ?? 7, 7, 30, 90])].filter((d) => d >= 1 && d <= 90).sort((a, b) => a - b), [recent]);
  const [days, setDays] = useState(recent?.days ?? 7);
  const now = Date.now();
  if (!recent || !all.length) return null;

  const since = now - days * DAY;
  const inWindow = all
    .map((row) => ({ row, within: row.commits.filter((c) => Date.parse(c.at) >= since) }))
    .filter((x) => x.within.length)
    .sort((a, b) => Date.parse(b.within[0].at) - Date.parse(a.within[0].at));
  // one scale for every row's bars: the busiest bucket of any
  const most = Math.max(1, ...inWindow.map(({ within }) => {
    const buckets = Math.min(days, 30);
    const width = (days * DAY) / buckets;
    const counts = new Map<number, number>();
    for (const c of within) {
      const b = Math.floor((now - Date.parse(c.at)) / width);
      counts.set(b, (counts.get(b) ?? 0) + 1);
    }
    return Math.max(0, ...counts.values());
  }));
  const last = [...all].sort((a, b) => Date.parse(b.commits[0].at) - Date.parse(a.commits[0].at)).slice(0, recent.count ?? 10);
  // said only where git was to be read and was not; a catalog set to snapshots alone says nothing
  const fromSnapshots = recent.source !== "snapshots" && all.some((r) => r.source === "snapshots");

  return (
    <section className="mb-14">
      <SectionTitle
        aside={
          <div role="group" aria-label="Window" className="inline-flex rounded-lg border border-line bg-surface p-0.5">
            {choices.map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                aria-pressed={d === days}
                className={
                  "rounded-md px-2.5 py-1 text-[12.5px] font-medium transition " +
                  (d === days ? "bg-surface-2 text-ink" : "text-ink-3 hover:text-ink")
                }
              >
                {d} days
              </button>
            ))}
          </div>
        }
      >
        Recently worked on
      </SectionTitle>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
        <Card className="min-w-0 self-start p-2">
          {inWindow.length ? (
            <ul>
              {inWindow.map(({ row, within }) => {
                const page = row.source !== "snapshots" ? commitsPage(row.repository) : undefined;
                const color = pipelineColor(row.pipeline.id);
                return (
                  <li key={row.pipeline.id} className="flex items-center gap-4 rounded-lg px-3 py-3 hover:bg-surface-2">
                    <span className="size-2 shrink-0 rounded-full" style={{ background: color }} />
                    <div className="min-w-0 flex-1 text-[13.5px]">
                      <div className="flex flex-wrap items-baseline gap-x-2 text-ink">
                        <RecLink r={row.pipeline} className="font-medium hover:underline" />
                        <span className="tnum text-[12.5px] text-ink-3">
                          {page ? (
                            <a href={page} target="_blank" rel="noreferrer" className="hover:text-ink hover:underline">
                              <Unit row={row} n={within.length} />
                            </a>
                          ) : (
                            <Unit row={row} n={within.length} />
                          )}{" "}
                          · <span title={fmtDateTime(within[0].at)}>{ago(within[0].at)}</span>
                        </span>
                      </div>
                      {within[0].subject && <div className="mt-0.5 truncate text-[12.5px] text-ink-3">{within[0].subject}</div>}
                    </div>
                    <Bars commits={within} days={days} now={now} color={color} most={most} />
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="px-3 py-6 text-center text-[13.5px] text-ink-3">Nothing in the last {days} days.</p>
          )}
        </Card>
        <Card className="min-w-0 self-start p-2">
          <div className="px-3 pb-1 pt-2 text-[12px] font-medium text-ink-3">Last {last.length} worked on</div>
          <ol>
            {last.map((row, i) => (
              <li key={row.pipeline.id} className="flex items-baseline gap-3 rounded-lg px-3 py-2 text-[13.5px] hover:bg-surface-2">
                <span className="tnum w-5 shrink-0 text-right text-[12px] text-ink-3">{i + 1}</span>
                <span className="size-2 shrink-0 translate-y-[-1px] self-center rounded-full" style={{ background: pipelineColor(row.pipeline.id) }} />
                <RecLink r={row.pipeline} className="min-w-0 flex-1 truncate font-medium text-ink hover:underline" />
                <span className="tnum shrink-0 text-[12px] text-ink-3" title={fmtDateTime(row.commits[0].at)}>
                  {ago(row.commits[0].at)}
                </span>
              </li>
            ))}
          </ol>
        </Card>
      </div>
      {fromSnapshots && (
        <p className="mt-3 text-[12.5px] text-ink-3">
          A pipeline whose repository could not be read when this catalog was built shows its snapshots, not its commits.
        </p>
      )}
    </section>
  );
}
