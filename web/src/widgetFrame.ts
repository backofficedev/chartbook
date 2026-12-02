/**
 * The page of the sandboxed frame a notebook's widget output is drawn in.
 *
 * A widget's saved state is the notebook author's: it can hold HTML (an HTML or
 * HTMLMath widget, a description, an Output widget's saved outputs), and
 * ipywidgets inserts that HTML as it is. So widgets are never drawn in the
 * site's own page. Each widget output is a frame of its own, sandboxed
 * ("allow-scripts", no same origin: its scripts cannot reach the site, its data
 * or the viewer's storage). The frame's own policy fetches nothing and runs
 * only scripts that carry its nonce: its own, and the widget code the page
 * hands it. A policy cannot say where a frame may go, though: the widget code
 * cleans the state's HTML of anything that navigates (widgetSanitize.ts), and
 * the page drops a frame that loads a second document (NotebookPage).
 *
 * How the code gets in: a frame with no origin may not load a file from disk, so
 * the page (which loaded vendor/widgets.js, the code as text) posts the code to
 * the frame once the frame has loaded, and the frame runs it, once, if it came
 * from the page.
 */

export type Colors = Partial<Record<"ink" | "ink2" | "ink3" | "surface" | "surface2" | "line" | "accent", string>>;

export type WidgetFrame = {
  /** The frame's name in its messages to the page: random, so that no other document can speak for it. */
  id: string;
  /** The model the output shows, and the saved state of the models it is linked with. */
  model: string;
  state: Record<string, unknown>;
  /** What the output shows when the widget cannot be drawn: its text. */
  text: string;
  nonce: string;
  /** The site's colours and scheme, so the widgets follow its light or dark theme. */
  colors?: Colors;
  scheme?: string;
};

/** The policy of a widget's frame: nothing fetched, only scripts with the nonce. */
export function framePolicy(nonce: string): string {
  return [
    "default-src 'none'",
    `script-src 'nonce-${nonce}'`,
    "style-src 'unsafe-inline'", // the widgets set their own layout in style attributes
    "img-src data: blob:",
    "font-src data:",
    "base-uri 'none'",
    "form-action 'none'",
  ].join("; ");
}

export function escapeHtml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

/** JSON that a <script> element holds as it is: no "</script>" or "<!--" in it can end the element. */
export function scriptJson(value: unknown): string {
  return JSON.stringify(value).replace(/</g, "\\u003c");
}

/** A colour from the site's own styles; anything else is left out. */
export function safeColor(value: string | undefined, fallback: string): string {
  const v = (value ?? "").trim();
  return /^(#[0-9a-f]{3,8}|(rgb|hsl|oklch|oklab|color)a?\([\w\s.,%/+-]*\))$/i.test(v) ? v : fallback;
}

/** A random token, for a frame's nonce and its name. */
export function newNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** The frame's colours: sent again when the site's theme changes, so the widgets keep their state. */
export function themeCss(colors: Colors = {}, scheme?: string): string {
  const ink = safeColor(colors.ink, "#141413");
  const ink2 = safeColor(colors.ink2, "#52514e");
  const ink3 = safeColor(colors.ink3, "#868580");
  const surface = safeColor(colors.surface, "#ffffff");
  const surface2 = safeColor(colors.surface2, "#f2f2ef");
  const line = safeColor(colors.line, "#d3d2cc");
  const accent = safeColor(colors.accent, "#2a78d6");
  // a frame whose scheme differs from its page's is painted white
  return `:root:root{color-scheme:${scheme === "dark" ? "dark" : "light"};--jp-widgets-color:${ink};--jp-widgets-label-color:${ink2};--jp-widgets-readout-color:${ink2};--jp-widgets-input-color:${ink};--jp-widgets-input-background-color:${surface};--jp-widgets-input-border-color:${line};--jp-widgets-slider-handle-background-color:${surface};--jp-widgets-slider-handle-border-color:${ink3};--jp-widgets-slider-active-handle-color:${accent};--jp-layout-color0:${surface};--jp-layout-color1:${surface};--jp-layout-color2:${surface2};--jp-layout-color3:${line};--jp-border-color1:${line};--jp-border-color2:${line};--jp-ui-font-color0:${ink};--jp-ui-font-color1:${ink};--jp-ui-font-color2:${ink2};--jp-ui-font-color3:${ink3};--jp-content-font-color1:${ink};--jp-brand-color1:${accent};--jp-widgets-font-size:13px;--jp-ui-font-family:"Inter Variable",system-ui,sans-serif}html,body{color:${ink2}}`;
}

export function widgetFrameDoc(f: WidgetFrame): string {
  const nonce = f.nonce.replace(/[^0-9a-zA-Z]/g, "");
  const id = JSON.stringify(f.id);
  // the frame's own script: it says first when it is about to leave its document (the page then removes it);
  // its height; the widget code from the page (from the page only, once); the theme
  const boot =
    `(function(){var l=function(){parent.postMessage({cbFrame:${id},leaving:true},"*")};addEventListener("beforeunload",l);addEventListener("pagehide",l);` +
    `var r=document.getElementById("cb-root"),n=${JSON.stringify(nonce)},done=false;` +
    `var p=function(){parent.postMessage({cbFrame:${id},h:Math.ceil(r.getBoundingClientRect().height)+2},"*")};` +
    `addEventListener("message",function(e){if(e.source!==parent||!e.data)return;var t=e.data.cbTheme;` +
    `if(typeof t==="string"){document.getElementById("cb-theme").textContent=t;return}` +
    `var w=e.data.cbWidgets;if(done||!w||typeof w.code!=="string"||typeof w.css!=="string")return;done=true;` +
    `var st=document.createElement("style");st.textContent=w.css;document.head.insertBefore(st,document.head.firstChild);` +
    `var s=document.createElement("script");s.nonce=n;s.textContent=w.code;document.body.appendChild(s)});` +
    `addEventListener("load",p);new ResizeObserver(p).observe(r);p()})()`;
  return (
    `<!doctype html><html><head><meta charset="utf-8">` +
    `<meta http-equiv="Content-Security-Policy" content="${escapeHtml(framePolicy(nonce))}">` +
    `<style>html,body{margin:0;background:transparent;font:13px/1.5 "Inter Variable",system-ui,sans-serif}#cb-root{display:flow-root;padding:6px 4px}pre{margin:0;white-space:pre-wrap;font:12px/1.5 ui-monospace,monospace}</style>` +
    `<style id="cb-theme">${themeCss(f.colors, f.scheme)}</style>` +
    `</head><body><div id="cb-root"><div data-cb-view="${escapeHtml(f.model)}"><pre>${escapeHtml(f.text)}</pre></div></div>` +
    `<script type="application/json" id="cb-widget-state">${scriptJson(f.state)}</script>` +
    `<script nonce="${nonce}">${boot}</script>` +
    `</body></html>`
  );
}
