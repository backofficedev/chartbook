import { own } from "../own";
import { Link } from "@tanstack/react-router";
import type { Rec } from "../data";
import { notebookRoute, pageTitle, type NavGroup, type NavItem } from "../sitePages";
import { safeUrl } from "../safe";
import { cx } from "./ui";

/** The pipeline's page list: what index_toc.md lists (the writer's `nav`), else every page by folder. */
export function navOf(p: Rec): NavGroup[] {
  if (Array.isArray(p.nav)) return p.nav;
  const pages = Object.keys(p.pages ?? {});
  return pages.length ? [{ items: pages.map((page) => ({ page })) }] : [];
}

function Item({ p, it, current, depth, dense }: { p: Rec; it: NavItem; current?: string; depth: number; dense?: boolean }) {
  const title = it.title ?? (it.page ? pageTitle(it.page, own(p.pages, it.page)) : it.url ?? "");
  const active = !!it.page && it.page === current;
  const row = cx(
    "block rounded-md px-2 leading-snug transition",
    dense ? "py-[5px] text-[13px]" : "py-1.5 text-[14px]",
    active ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink",
  );
  return (
    <li>
      {it.page ? (
        <Link
          to="/p/$pipe"
          params={{ pipe: p.key }}
          search={{ tab: `page:${it.page}` } as any}
          title={it.page}
          aria-current={active ? "page" : undefined}
          className={row}
        >
          {title}
        </Link>
      ) : it.notebook ? (
        <Link {...(notebookRoute(it.notebook) as any)} title={it.notebook} className={row}>
          {title}
        </Link>
      ) : (
        <a href={safeUrl(it.url)} target="_blank" rel="noreferrer" className={row}>
          {title}
        </a>
      )}
      {it.children && it.children.length > 0 && (
        <ul className={cx("ml-2 border-l border-line pl-1.5", dense ? "mt-0.5" : "mt-1")}>
          {it.children.map((c, i) => (
            <Item key={i} p={p} it={c} current={current} depth={depth + 1} dense={dense} />
          ))}
        </ul>
      )}
    </li>
  );
}

/**
 * A pipeline's own pages, grouped under each caption, in the author's order: in the sidebar
 * (*dense*) and on the pipeline's Pages tab. *current* is the open page's path.
 */
export function SiteNav({ p, current, dense }: { p: Rec; current?: string; dense?: boolean }) {
  const groups = navOf(p);
  if (!groups.length) return null;
  return (
    <div data-site-nav="" className={dense ? "space-y-3" : "space-y-6"}>
      {groups.map((g, i) => (
        <div key={i}>
          {g.caption && (
            <div className={cx("px-2 font-semibold uppercase tracking-wide text-ink-3", dense ? "mb-1 text-[10.5px]" : "mb-2 text-[11.5px]")}>{g.caption}</div>
          )}
          <ul className="space-y-0.5">
            {g.items.map((it, j) => (
              <Item key={j} p={p} it={it} current={current} depth={0} dense={dense} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
