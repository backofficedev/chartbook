import type { Rec } from "./data";

export type NoteCollection = {
  id: string;
  collection: string;
  pipeline: string;
  name: string;
  description: string;
  lead: Rec;
  items: Rec[];
  tags: string[];
};

function notePath(r: Rec): string {
  const loc = r.location;
  if (loc && typeof loc === "object" && typeof loc.path === "string" && loc.path) {
    return loc.path;
  }
  return r.id ?? "";
}

export function isNotebookNote(r: Rec): boolean {
  if (r.kind === "Notebook" || r.format === "notebook") return true;
  return notePath(r).toLowerCase().endsWith(".ipynb");
}

function leadSortKey(r: Rec): [number, number, string, string] {
  const raw = notePath(r).replace(/\\/g, "/").replace(/^\.\//, "");
  const parts = raw.split("/").filter(Boolean);
  const depth = parts.length;
  const base = (parts[parts.length - 1] ?? "").toLowerCase();
  const isNb = isNotebookNote(r);
  const tier = r.lead === true ? 0 : base === "index.md" ? 1 : !isNb ? 2 : 3;
  return [tier, depth, raw.toLowerCase(), (r.name || r.id || "").toLowerCase()];
}

function cmpLead(a: Rec, b: Rec): number {
  const ka = leadSortKey(a);
  const kb = leadSortKey(b);
  if (ka[0] !== kb[0]) return ka[0] - kb[0];
  if (ka[1] !== kb[1]) return ka[1] - kb[1];
  if (ka[2] !== kb[2]) return ka[2].localeCompare(kb[2]);
  return ka[3].localeCompare(kb[3]);
}

/**
 * Group notes/notebooks with `collection` set, picking the lead note by:
 * 1) explicit `lead === true`, 2) `index.md`, 3) first `.md` (shallowest/alphabetical),
 * 4) first `.ipynb` (shallowest/alphabetical).
 */
export function buildNoteCollections(allNotes: Rec[]): NoteCollection[] {
  const groups = new Map<string, { collection: string; pipeline: string; items: Rec[] }>();
  for (const r of allNotes) {
    if (r.kind !== "Note" && r.kind !== "Notebook") continue;
    const col = typeof r.collection === "string" ? r.collection.trim() : "";
    if (!col) continue;
    const pid = r.pipeline ?? "";
    const key = `${pid}\0${col}`;
    const existing = groups.get(key);
    if (existing) existing.items.push(r);
    else groups.set(key, { collection: col, pipeline: pid, items: [r] });
  }

  const out: NoteCollection[] = [];
  for (const { collection, pipeline, items } of groups.values()) {
    const sorted = [...items].sort(cmpLead);
    const lead = sorted[0];
    const rest = sorted.slice(1).sort((a, b) => {
      const oa = typeof a.order === "number" ? a.order : Number.POSITIVE_INFINITY;
      const ob = typeof b.order === "number" ? b.order : Number.POSITIVE_INFINITY;
      if (oa !== ob) return oa - ob;
      const na = isNotebookNote(a) ? 1 : 0;
      const nb = isNotebookNote(b) ? 1 : 0;
      if (na !== nb) return na - nb;
      return (a.name || a.id).localeCompare(b.name || b.id, undefined, { numeric: true });
    });
    const ordered = [lead, ...rest];
    const tags: string[] = [];
    for (const item of ordered) {
      for (const t of item.tags ?? []) {
        if (!tags.includes(t)) tags.push(t);
      }
    }
    out.push({
      id: pipeline ? `${pipeline}:note_collection/${collection}` : `note_collection/${collection}`,
      collection,
      pipeline,
      name: lead.name || collection,
      description: lead.description || `${ordered.length} notes in ${collection}`,
      lead,
      items: ordered,
      tags,
    });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

export function collectionSearchRecords(allNotes: Rec[]): Rec[] {
  return buildNoteCollections(allNotes).map((c) => ({
    kind: "NoteCollection",
    id: c.id,
    key: c.id,
    collection: c.collection,
    pipeline: c.pipeline,
    name: c.name,
    description: c.description,
    tags: c.tags,
    lead: c.lead,
    note_count: c.items.length,
    docs_text: c.items.map((it) => `${it.name ?? ""} ${it.description ?? ""}`).join("\n"),
  })) as Rec[];
}
