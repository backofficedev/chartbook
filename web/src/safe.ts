import DOMPurify from "dompurify";

/** Of a style attribute, its text-align alone: how a table's column reads, and nothing that places anything. */
export function alignOnly(style: string): string {
  const align = /(?:^|;)\s*text-align\s*:\s*(left|right|center|justify|start|end)\s*(?:;|$)/i.exec(style);
  return align ? `text-align: ${align[1].toLowerCase()}` : "";
}

let hooked = false;
let onlyAlign = false;

/**
 * HTML from a write-up or a notebook output, as this page may hold it: no
 * script, no handler, no link that runs code. HTML that needs its scripts is
 * drawn in a sandboxed frame instead (NotebookPage's ScriptedHtml).
 */
export function sanitizeHtml(html: string, untrusted = false): string {
  if (!hooked) {
    hooked = true;
    DOMPurify.addHook("uponSanitizeAttribute", (_el, attr) => {
      if (!onlyAlign || attr.attrName !== "style") return;
      attr.attrValue = alignOnly(attr.attrValue);
      attr.keepAttr = attr.attrValue !== "";
    });
  }
  onlyAlign = untrusted;
  const clean = DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true, svg: true },
    FORBID_TAGS: ["style", "form", "input", "button"],
    // a site laid out from a store: no attribute that places or styles what it inserts (a link drawn over
    // the whole page, made of this page's own classes), nor one that takes this page's element ids. Of a
    // style only its text-align is kept (alignOnly): a table's columns
    ...(untrusted ? { FORBID_ATTR: ["class", "id", "srcset"] } : {}),
  });
  return untrusted ? withoutRemotePictures(clean) : clean;
}

/** Whether a picture's address is fetched from elsewhere: a web address, or one with no scheme that names a host. */
export function isRemote(url?: string | null): boolean {
  if (!url) return false;
  // As the browser reads it: `http:host/x`, `/\\host/x` and a tab in the scheme are web addresses too
  try {
    const at = new URL(url, location.href);
    return /^https?:$/.test(at.protocol) && at.origin !== location.origin;
  } catch {
    return /^\s*(https?:|[\\/]{2})/i.test(url);
  }
}

/**
 * A site laid out from a store fetches nothing from elsewhere when a page is opened: a picture at a web
 * address in what anyone who writes to the store wrote would tell them who reads the page, when, and from
 * where. It is said by its words, as a stored write-up's picture is (`(picture: …)`).
 */
function withoutRemotePictures(html: string): string {
  if (!/<(img|image|video|audio|source|picture)\b/i.test(html)) return html;
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, "text/html");
  for (const el of Array.from(doc.body.querySelectorAll("img, image, video, audio, source"))) {
    const urls = ["src", "href", "xlink:href", "poster"].map((a) => el.getAttribute(a));
    if (!urls.some(isRemote)) continue;
    const said = doc.createElement("em");
    said.textContent = `(picture: ${el.getAttribute("alt") || el.getAttribute("title") || "not shown"})`;
    el.replaceWith(said);
  }
  return doc.body.innerHTML;
}

/** A link a page may follow: web, mail, this site's own paths and anchors, and pictures written inline. */
export function safeUrl(url?: string): string | undefined {
  if (!url) return undefined;
  const u = url.trim();
  if (/^(https?:|mailto:|#|\.{0,2}\/|[\w.-]+(\/|$|\.html|#))/i.test(u) && !/^javascript:/i.test(u)) return u;
  if (/^data:image\/(png|jpeg|gif|webp|svg\+xml);base64,/i.test(u)) return u;
  return undefined;
}
