// What a notebook's page shows when the site has no cells of it to draw.

/**
 * What a notebook's page says in place of its cells, or null when it has cells to draw. The writer wrote a data
 * file only for a notebook it read (`cells`): a page that asked for one anyway waited forever on a 404.
 */
export function notebookAbsent(r: { cells?: boolean; too_large?: number; unreadable?: boolean; cell_count?: number; [k: string]: unknown }, err?: string | null): string | null {
  if (r.cells && !err) return r.cell_count === 0 ? "This notebook has no cells." : null;
  if (err) return "This notebook's cells could not be loaded. Build the site again.";
  if (r.too_large) return "This notebook is too large to show here.";
  if (r.unreadable) return "This notebook's file could not be read when the site was built.";
  return "This notebook's file was not found when the site was built.";
}
