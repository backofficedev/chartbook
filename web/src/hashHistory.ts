// The router's hash history, with links written relative to the page they are on.
//
// TanStack's createHashHistory writes a link as `${location.pathname}#/p/…`: served
// from a site's root that is "/#/p/…", which opened in a new tab from a copy of the
// site in a folder (file://) or under a sub-path leads to the wrong place. A link of
// only "#/p/…" is read against the page it is on, wherever that is.
import { createBrowserHistory, parseHref } from "@tanstack/history";

/** The href of a route path: "#/p/acme/table/x", never "/#/p/…" or a path with the page's own folder in it. */
export function relativeHashHref(href: string): string {
  return `#${href}`;
}

/** The route path a window's hash (and search) name: "#/p/a?x=1#here" → "/p/a?x=1#here" (as createHashHistory reads it). */
export function hashRoutePath(hash: string, search: string): string {
  let hashIndex = hash.indexOf("#", 1);
  if (hashIndex < 0) hashIndex = hash.length;
  return `${hash ? hash.slice(1, hashIndex) : "/"}${search}${hash.slice(hashIndex)}`;
}

/** createHashHistory's history, every href it writes relative ("#/…"). */
export function relativeHashHistory(win: Window = window) {
  return createBrowserHistory({
    window: win,
    parseLocation: () => parseHref(hashRoutePath(win.location.hash, win.location.search), win.history.state),
    createHref: relativeHashHref,
  });
}
