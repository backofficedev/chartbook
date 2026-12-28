import { headingNamed } from "./text";

/**
 * The place in a write-up that a link's `#name` means: what has that ID, else the heading that GitHub gives that anchor.
 * MyST's own IDs differ from GitHub's where a heading begins with a number or has a letter past ASCII: "1. Introduction"
 * is `id-1-introduction` here, and `#1-introduction` in the README's table of contents.
 */
export function sectionOf(name: string, texts: Element[]): Element | undefined {
  for (const text of texts) {
    const named = [...text.querySelectorAll("[id]")].find((e) => e.id === name);
    if (named) return named;
  }
  const headings = texts.flatMap((text) => [...text.querySelectorAll("h1, h2, h3, h4, h5, h6")]);
  const place = headingNamed(name, headings.map((h) => h.textContent ?? ""));
  return headings.find((_, i) => i === place);
}

/** Every write-up drawn on the page now: a notebook has one for each of its cells. */
export const writeUps = () => [...document.querySelectorAll("main .prose-cb")];
