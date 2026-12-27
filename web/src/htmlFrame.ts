// The page of the sandboxed frame that a notebook output's HTML is drawn in (components/Frame.tsx).
// Pure text, apart from the component so that it can be tested (test/htmlFrame.test.ts).

/** The site's own colours, which a frame of its own does not have. */
export type FrameColors = Record<"ink" | "ink2" | "ink3" | "line" | "lineStrong", string>;

/** A dataframe's look, as index.css gives `.nb-html` in the page itself. An output's own style comes after it, and holds. */
const tableCss = (c: FrameColors) =>
  "#cb-root{max-height:28rem;overflow:auto;scrollbar-width:thin}" +
  "table{border:0;border-collapse:collapse;font-size:12.5px;font-variant-numeric:tabular-nums}" +
  `th,td{border:0;border-bottom:1px solid ${c.line};padding:4px 12px 4px 0;text-align:right;white-space:nowrap}` +
  `thead th{border-bottom:1px solid ${c.lineStrong};color:${c.ink};font-weight:600}` +
  `tbody th{color:${c.ink3};font-weight:500}`;

/**
 * @param scripted Whether the output runs scripts of its own (Altair, Bokeh): it is drawn as it says, and only an
 * output that runs none takes the look of the page's tables.
 */
export function htmlFrame(o: { html: string; id: string; untrusted: boolean; scripted: boolean; dark: boolean; colors: FrameColors }): string {
  const csp = o.untrusted
    ? `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:;">`
    : "";
  return (
    `<!doctype html><html><head><meta charset="utf-8">${csp}<style>html{color-scheme:${o.dark ? "dark" : "light"}}` +
    `html,body{margin:0;background:transparent;color:${o.colors.ink2};font:13px/1.5 "Inter Variable",system-ui,sans-serif}` +
    `${o.scripted ? "" : tableCss(o.colors)}</style></head><body><div id="cb-root" style="display:flow-root">${o.html}</div>` +
    `<script>(function(){var r=document.getElementById("cb-root");var p=function(){parent.postMessage({cbFrame:${JSON.stringify(o.id)},h:Math.ceil(r.getBoundingClientRect().height)+2},"*")};` +
    `addEventListener("load",p);new ResizeObserver(p).observe(r);p()})()</script></body></html>`
  );
}
