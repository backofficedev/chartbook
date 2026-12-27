import { Shield } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { htmlFrame } from "../htmlFrame";
import { useTheme } from "../theme";
import { newNonce } from "../widgetFrame";
import { cx } from "./ui";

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
 * HTML of a notebook's output in a sandboxed frame: output that runs scripts (Altair, Bokeh, folium), which cannot
 * reach this page, its data, or the viewer's storage; and in a site laid out from a store any HTML at all, which looks
 * as the same output does in the page itself (htmlFrame.ts). The frame reports its height so it fits its content.
 */
export function ScriptedHtml({ html, untrusted = false, scripted = true }: { html: string; untrusted?: boolean; scripted?: boolean }) {
  const { ref, id, h } = useFrame();
  // a frame whose scheme differs from its page's is painted white, under the dark theme's light ink
  const theme = useTheme();
  const page = getComputedStyle(document.documentElement);
  const color = (name: string) => page.getPropertyValue(name);
  const doc = htmlFrame({
    html, id, untrusted, scripted, dark: theme === "dark",
    colors: { ink: color("--ink"), ink2: color("--ink-2"), ink3: color("--ink-3"), line: color("--line"), lineStrong: color("--line-strong") },
  });
  return (
    <div>
      <iframe ref={ref} title={scripted ? "Interactive output" : "Output"} sandbox="allow-scripts allow-popups" srcDoc={doc} className={cx("w-full", scripted && "rounded-lg border border-line bg-surface")} style={{ height: h }} />
      {scripted && (
        <div className="mt-1 flex items-center gap-1 text-[11.5px] text-ink-3">
          <Shield className="size-3" /> Interactive output, run in a frame of its own
        </div>
      )}
    </div>
  );
}
