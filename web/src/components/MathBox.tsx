import { useLayoutEffect, useRef, type ReactNode } from "react";

/**
 * The box of a formula in a line of someone else's text, which nothing in it is drawn outside of.
 * One wider than the column scrolls in it, and only that one: a box that scrolls has its baseline at its
 * bottom, so every other formula would stand above its line.
 */
export function MathBox({ html, children }: { html?: string; children?: ReactNode }) {
  const box = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => el.classList.toggle("is-wide", el.scrollWidth > el.clientWidth + 1);
    measure();
    // in a tab that is not shown yet, before the fonts have come, or in a window made smaller
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [html, children]);
  return html === undefined ? <span ref={box} className="cb-math-box">{children}</span> : <span ref={box} className="cb-math-box" dangerouslySetInnerHTML={{ __html: html }} />;
}
