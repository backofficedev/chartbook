// Which cb: pictures of a page are drawn in place: the shell's own word, from the tree it renders.
// The writer gives one payload per href (crosslinks.build_react_cb_embeds: its route, record and
// whether it has anything to draw); where each picture stands, and the cap of embeds a page draws,
// are read here, in a pass over the page's trees before any is drawn. So the answer is the same
// however the page renders, and nothing hangs on the writer seeing the text as MyST does.

import { own } from "./own.ts";
import type { MystNode } from "./myst";

/** A page draws so many embeds in place (crosslinks.MAX_EMBEDS_PER_PAGE); any more are links. */
export const MAX_EMBEDS_PER_PAGE = 50;

/** What the pass reads of a payload: whether its record has anything to draw (a note has not). */
export type Drawable = { drawable?: boolean };

/** The key of the map a picture names, by its URL as written: only the map's own keys. */
export function embedKey(n: MystNode, embeds?: Record<string, unknown>): string | undefined {
  if (!embeds) return undefined;
  for (const u of [n.urlSource, n.url]) if (typeof u === "string" && Object.prototype.hasOwnProperty.call(embeds, u)) return u;
  return undefined;
}

/**
 * The nodes a picture stands alone in when it is their child: the flow of the page, a list item, a
 * quote, a directive's body. A picture anywhere else (a paragraph with more in it, a heading, a table
 * cell, a link, emphasis) is in a line of text: a link.
 */
const FLOW = new Set([
  "root", "block", "blockquote", "list", "listItem", "footnoteDefinition", "admonition", "definitionDescription", "container",
  "details", "card", "aside", "grid", "tabSet", "tabItem", "div", "section",
]);

/** One text of a page: its tree and its map of embeds. */
export type EmbedText = { tree?: MystNode | null; embeds?: Record<string, Drawable> };

/**
 * The cb: pictures of a page's texts drawn in place, in the order of the texts and of each tree: those
 * alone in their paragraph (or met in the flow of the page), whose record has something to draw, the
 * first MAX_EMBEDS_PER_PAGE of the page less *before* (what texts above, rendered on their own, drew).
 * *count* is how many this pass drew.
 */
export function drawnEmbeds(texts: EmbedText[], before = 0, cap = MAX_EMBEDS_PER_PAGE): { drawn: WeakSet<MystNode>; count: number } {
  const drawn = new WeakSet<MystNode>();
  let count = 0;
  const consider = (n: MystNode, embeds: Record<string, Drawable>) => {
    const key = embedKey(n, embeds);
    if (key === undefined || own(embeds, key)?.drawable === false || before + count >= cap) return;
    drawn.add(n);
    count += 1;
  };
  const walk = (n: MystNode, embeds: Record<string, Drawable>, flow: boolean) => {
    if (n.type === "image") {
      if (flow) consider(n, embeds);
      return;
    }
    if (n.type === "paragraph" && flow && n.children?.length === 1 && n.children[0].type === "image") {
      consider(n.children[0], embeds);
      return;
    }
    const inner = flow && FLOW.has(n.type);
    for (const c of n.children ?? []) walk(c, embeds, inner);
  };
  for (const { tree, embeds } of texts) if (tree && embeds) walk(tree, embeds, true);
  return { drawn, count };
}
