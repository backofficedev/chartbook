// A row of tabs wider than its page, as on a phone: which of its ends has more, and where to scroll it. Tested by Node (test/tabRow.test.ts).

type Row = { scrollLeft: number; clientWidth: number; scrollWidth: number };

/** Whether tabs are out of sight before the row's left edge and after its right one. A pixel is a browser's rounding, and no tab. */
export function outOfSight({ scrollLeft, clientWidth, scrollWidth }: Row): { before: boolean; after: boolean } {
  return { before: scrollLeft > 1, after: scrollWidth - clientWidth - scrollLeft > 1 };
}

/** Where the row scrolls to so that a tab is whole, clear of the signs at its ends; where it is, if it is whole already. */
export function toShow({ scrollLeft, clientWidth }: Row, tab: { left: number; width: number }, sign = 40): number {
  if (tab.left - sign < scrollLeft) return Math.max(0, tab.left - sign);
  if (tab.left + tab.width + sign > scrollLeft + clientWidth) return tab.left + tab.width + sign - clientWidth;
  return scrollLeft;
}
