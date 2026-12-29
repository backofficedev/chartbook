// A page that is open when its site is built again: the site's data is read once, when the page loads, so the page
// kept the old lists and pages until someone reloaded it. On a move to another page the shell reads the site's
// stamp (stamp.js, a line the writer puts beside site.js: when the site was made) and, where it is no longer the one
// this page was loaded with, loads the page again at the address it is going to.

/** Where a page remembers the stamp it last reloaded for: a browser that hands it the same old data again is not asked twice. */
export const RELOADED_FOR = "cb-reloaded-for";

/**
 * Whether to load the page again, on reading the site's stamp.
 *
 * @param loaded The stamp of the data this page has (`generated_at`).
 * @param read The stamp just read from the site.
 * @param reloadedFor The stamp this page already reloaded for, if any.
 */
export function shouldReload(loaded: string | undefined, read: unknown, reloadedFor: string | null): boolean {
  return typeof read === "string" && read !== "" && Boolean(loaded) && read !== loaded && read !== reloadedFor;
}

/**
 * Read the stamp on each move to another page (*onMove* registers a listener), and reload where the site was built
 * again. The stamp is a script, as the site's data is: it is read where the site is opened from a disk, which a
 * fetch is not. A site with no stamp, one made by an earlier ChartBook, is never asked for one.
 */
export function watchForRebuild(loaded: string | undefined, stamped: boolean, onMove: (listener: () => void) => void): void {
  if (!stamped || !loaded) return;
  let reading = false; // one reading at a time, however fast the moves
  (window as any).__cb_built = (read: unknown) => {
    try {
      if (!shouldReload(loaded, read, sessionStorage.getItem(RELOADED_FOR))) return;
      sessionStorage.setItem(RELOADED_FOR, read as string);
    } catch {
      return; // nowhere to remember that it reloaded: it stays as it is, and never reloads in a circle
    }
    window.location.reload();
  };
  onMove(() => {
    if (reading) return;
    reading = true;
    const script = document.createElement("script");
    script.src = `./stamp.js?${Date.now()}`; // never the copy a browser kept
    script.onload = script.onerror = () => {
      reading = false;
      script.remove();
    };
    document.head.append(script);
  });
}
