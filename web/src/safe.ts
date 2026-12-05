import DOMPurify from "dompurify";

/**
 * HTML from a write-up or a notebook output, as this page may hold it: no
 * script, no handler, no link that runs code. HTML that needs its scripts is
 * drawn in a sandboxed frame instead (NotebookPage's ScriptedHtml).
 */
export function sanitizeHtml(html: string, untrusted = false): string {
  return DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true, svg: true },
    FORBID_TAGS: ["style", "form", "input", "button"],
    // a site laid out from a store: no attribute that places or styles what it inserts (a link drawn over
    // the whole page, made of this page's own classes), nor one that takes this page's element ids
    ...(untrusted ? { FORBID_ATTR: ["style", "class", "id"] } : {}),
  });
}

/** A link a page may follow: web, mail, this site's own paths and anchors, and pictures written inline. */
export function safeUrl(url?: string): string | undefined {
  if (!url) return undefined;
  const u = url.trim();
  if (/^(https?:|mailto:|#|\.{0,2}\/|[\w.-]+(\/|$|\.html|#))/i.test(u) && !/^javascript:/i.test(u)) return u;
  if (/^data:image\/(png|jpeg|gif|webp|svg\+xml);base64,/i.test(u)) return u;
  return undefined;
}
