import { Shield } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTheme } from "../theme";
import { newNonce } from "../widgetFrame";

// ---- HTML in a frame of its own: output that runs scripts, and any HTML of a site laid out from a store ----

let frames = 0;

/**
 * A frame's name, and its height as the frame reports it, so that it fits its
 * content. The name is random: a page the frame was sent to cannot guess it.
 * `alive` is cleared to stop taking the frame's word for its height. A frame
 * that says it is leaving its document calls `onLeave`.
 */
export function useFrame(onLeave?: () => void) {
  const ref = useRef<HTMLIFrameElement>(null);
  const alive = useRef(true);
  const leave = useRef(onLeave);
  leave.current = onLeave;
  const [h, setH] = useState(160);
  const id = useMemo(() => `cb-frame-${++frames}-${newNonce()}`, []);
  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      if (!alive.current || e.source !== ref.current?.contentWindow || e.data?.cbFrame !== id) return;
      if (e.data.leaving === true) {
        if (leave.current) {
          alive.current = false;
          leave.current();
        }
        return;
      }
      setH(Math.min(4000, Math.max(40, Number(e.data.h) || 40)));
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [id]);
  return { ref, id, h, alive };
}

/**
 * Output that runs scripts (Altair, Bokeh, folium) is drawn in a
 * sandboxed frame: its scripts run, but they cannot reach this page, its data,
 * or the viewer's storage. The frame reports its height so it fits its content.
 */
export function ScriptedHtml({ html, untrusted = false }: { html: string; untrusted?: boolean }) {
  const { ref, id, h } = useFrame();
  // a frame whose scheme differs from its page's is painted white, under the dark theme's light ink
  const theme = useTheme();
  const page = getComputedStyle(document.documentElement);
  const ink = page.getPropertyValue("--ink-2");
  const csp = untrusted
    ? `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:;">`
    : "";
  const doc = `<!doctype html><html><head><meta charset="utf-8">${csp}<style>html{color-scheme:${theme === "dark" ? "dark" : "light"}}html,body{margin:0;background:transparent;color:${ink};font:13px/1.5 "Inter Variable",system-ui,sans-serif}</style></head><body><div id="cb-root" style="display:flow-root">${html}</div><script>(function(){var r=document.getElementById("cb-root");var p=function(){parent.postMessage({cbFrame:${JSON.stringify(id)},h:Math.ceil(r.getBoundingClientRect().height)+2},"*")};addEventListener("load",p);new ResizeObserver(p).observe(r);p()})()</script></body></html>`;
  return (
    <div>
      <iframe ref={ref} title="Interactive output" sandbox="allow-scripts allow-popups" srcDoc={doc} className="w-full rounded-lg border border-line bg-surface" style={{ height: h }} />
      <div className="mt-1 flex items-center gap-1 text-[11.5px] text-ink-3">
        <Shield className="size-3" /> Interactive output, run in a frame of its own
      </div>
    </div>
  );
}

