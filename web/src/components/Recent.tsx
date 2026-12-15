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

type View = { kind: "days"; days: number } | { kind: "count"; count: number };

export function RecentWork() {
  const recent = site.recent;
  const all = useMemo(rows, []);
  const dayChoices = useMemo(
    () => [...new Set([recent?.days ?? 7, 7, 30, 90])].filter((d) => d >= 1 && d <= 90).sort((a, b) => a - b),
    [recent],
  );
  const countChoices = useMemo(
    () => (all.length > 10 ? [5, 10, all.length] : [5, 10]),
    [all.length],
  );
  const [view, setView] = useState<View>({ kind: "days", days: recent?.days ?? 7 });
  const now = Date.now();
  if (!recent || !all.length) return null;

  const days = view.kind === "days" ? view.days : 7;
  const since = now - days * DAY;
  const inWindow =
    view.kind === "days"
      ? all
          .map((row) => ({ row, within: row.commits.filter((c) => Date.parse(c.at) >= since) }))
          .filter((x) => x.within.length)
          .sort((a, b) => Date.parse(b.within[0].at) - Date.parse(a.within[0].at))
      : [];
  // one scale for every row's bars: the busiest bucket of any
  const most = Math.max(
    1,
    ...inWindow.map(({ within }) => {
      const buckets = Math.min(days, 30);
      const width = (days * DAY) / buckets;
      const counts = new Map<number, number>();
      for (const c of within) {
        const b = Math.floor((now - Date.parse(c.at)) / width);
        counts.set(b, (counts.get(b) ?? 0) + 1);
      }
      return Math.max(0, ...counts.values());
    }),
  );
  const byCount =
    view.kind === "count"
      ? [...all]
          .sort((a, b) => Date.parse(b.commits[0].at) - Date.parse(a.commits[0].at))
          .slice(0, view.count)
      : [];
  // said only where git was to be read and was not; a catalog set to snapshots alone says nothing
  const fromSnapshots = recent.source !== "snapshots" && all.some((r) => r.source === "snapshots");

  return (
    <section className="mb-14">
      <SectionTitle
        aside={
          <div className="flex flex-wrap items-center gap-2">
            <div role="group" aria-label="By count" className="inline-flex rounded-lg border border-line bg-surface p-0.5">
              {countChoices.map((c) => {
                const active = view.kind === "count" && view.count === c;
                const label = c === all.length && c > 10 ? "All" : `Last ${c}`;
                return (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setView({ kind: "count", count: c })}
                    aria-pressed={active}
                    className={
                      "rounded-md px-2.5 py-1 text-[12.5px] font-medium transition " +
                      (active ? "bg-surface-2 text-ink" : "text-ink-3 hover:text-ink")
                    }
                  >
                    {label}
                  </button>
                );
              })}
            </div>
            <div role="group" aria-label="By time window" className="inline-flex rounded-lg border border-line bg-surface p-0.5">
              {dayChoices.map((d) => {
                const active = view.kind === "days" && view.days === d;
                return (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setView({ kind: "days", days: d })}
                    aria-pressed={active}
                    className={
                      "rounded-md px-2.5 py-1 text-[12.5px] font-medium transition " +
                      (active ? "bg-surface-2 text-ink" : "text-ink-3 hover:text-ink")
                    }
                  >
                    {d}d
                  </button>
                );
              })}
            </div>
          </div>
        }
      >
        Recently worked on
      </SectionTitle>
      <Card className="p-2">
        {view.kind === "days" ? (
          inWindow.length ? (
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
            <p className="px-3 py-6 text-center text-[13.5px] text-ink-3">
              Nothing in the last {days} days.{" "}
              <button
                type="button"
                onClick={() => setView({ kind: "count", count: 5 })}
                className="font-medium text-ink underline-offset-2 hover:underline"
              >
                Show last 5
              </button>
            </p>
          )
        ) : (
          <ul>
            {byCount.map((row) => {
              const page = row.source !== "snapshots" ? commitsPage(row.repository) : undefined;
              const color = pipelineColor(row.pipeline.id);
              const latest = row.commits[0];
              return (
                <li key={row.pipeline.id} className="flex items-center gap-4 rounded-lg px-3 py-3 hover:bg-surface-2">
                  <span className="size-2 shrink-0 rounded-full" style={{ background: color }} />
                  <div className="min-w-0 flex-1 text-[13.5px]">
                    <div className="flex flex-wrap items-baseline gap-x-2 text-ink">
                      <RecLink r={row.pipeline} className="font-medium hover:underline" />
                      <span className="tnum text-[12.5px] text-ink-3">
                        {page ? (
                          <a href={page} target="_blank" rel="noreferrer" className="hover:text-ink hover:underline">
                            <Unit row={row} n={row.commits.length} />
                          </a>
                        ) : (
                          <Unit row={row} n={row.commits.length} />
                        )}{" "}
                        · <span title={fmtDateTime(latest.at)}>{ago(latest.at)}</span>
                      </span>
                    </div>
                    {latest.subject && <div className="mt-0.5 truncate text-[12.5px] text-ink-3">{latest.subject}</div>}
                  </div>
                  <span className="tnum shrink-0 text-[12px] text-ink-3" title={fmtDateTime(latest.at)}>
                    {fmtDateTime(latest.at)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      {fromSnapshots && (
        <p className="mt-3 text-[12.5px] text-ink-3">
          A pipeline whose repository could not be read when this catalog was built shows its snapshots, not its commits.
        </p>
      )}
    </section>
  );
}
