// What a printed page needs that a style sheet cannot do alone (index.css, print): Plotly sizes a drawing in pixels for
// the screen. A chart of the site's is drawn anew for paper (components/Plot.tsx), and what cannot be is set smaller, whole.

/** How wide a drawing is on paper, in pixels: as an upright sheet is between its margins, whatever the window was. */
export const SHEET = 660;

/** How high a framed chart may be: a sheet on its side has room for it under the title. */
const HIGH = 440;

/** How much smaller a drawing is set to be whole on a sheet; never larger than it is. */
export const fit = (width: number, height = 0): number => Math.min(1, SHEET / Math.max(width, 1), height ? HIGH / height : 1);

/** Calls *before* as the browser begins to print and *after* when it has, until the function it returns is called. */
export function onPrint(before: () => void, after: () => void): () => void {
  window.addEventListener("beforeprint", before);
  window.addEventListener("afterprint", after);
  return () => {
    window.removeEventListener("beforeprint", before);
    window.removeEventListener("afterprint", after);
  };
}
