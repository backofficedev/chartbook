// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { buildNoteCollections, collectionSearchRecords } from "../src/noteCollections.ts";

const note = (over: Record<string, any>) => ({
  kind: "Note",
  id: "org/p:note/n",
  key: "k",
  pipeline: "org/p",
  name: "N",
  description: "Desc",
  ...over,
}) as any;

test("buildNoteCollections selects lead by explicit lead, then index.md, then first .md, then first .ipynb", () => {
  // 1. Explicit lead wins over index.md
  const c1 = buildNoteCollections([
    note({ id: "org/p:note/idx", collection: "g1", name: "Index", location: { path: "./notes/index.md" } }),
    note({ id: "org/p:note/exec", collection: "g1", name: "Exec", lead: true, location: { path: "./notes/exec.md" } }),
  ]);
  assert.equal(c1[0].lead.id, "org/p:note/exec");

  // 2. index.md wins over alphabetically earlier .md
  const c2 = buildNoteCollections([
    note({ id: "org/p:note/alpha", collection: "g2", name: "Alpha", location: { path: "./notes/alpha.md" } }),
    note({ id: "org/p:note/idx", collection: "g2", name: "Index", location: { path: "./notes/index.md" } }),
  ]);
  assert.equal(c2[0].lead.id, "org/p:note/idx");

  // 3. First .md wins over .ipynb (even if .ipynb is alphabetically earlier)
  const c3 = buildNoteCollections([
    note({ id: "org/p:note/a_nb", collection: "g3", name: "A Notebook", format: "notebook", location: { path: "./a.ipynb" } }),
    note({ id: "org/p:note/z_md", collection: "g3", name: "Z Note", location: { path: "./z.md" } }),
  ]);
  assert.equal(c3[0].lead.id, "org/p:note/z_md");

  // 4. First .ipynb when no .md exists
  const c4 = buildNoteCollections([
    note({ id: "org/p:note/b_nb", collection: "g4", name: "B Notebook", format: "notebook", location: { path: "./b.ipynb" } }),
    note({ id: "org/p:note/a_nb", collection: "g4", name: "A Notebook", format: "notebook", location: { path: "./a.ipynb" } }),
  ]);
  assert.equal(c4[0].lead.id, "org/p:note/a_nb");
});

test("collectionSearchRecords produces NoteCollection records pointing to lead", () => {
  const recs = collectionSearchRecords([
    note({ id: "org/p:note/exec", collection: "outlook", name: "Executive Summary", lead: true, tags: ["Macro"] }),
    note({ id: "org/p:note/part1", collection: "outlook", name: "Part 1", tags: ["Rates"] }),
  ]);
  assert.equal(recs.length, 1);
  assert.equal(recs[0].kind, "NoteCollection");
  assert.equal(recs[0].name, "Executive Summary");
  assert.equal(recs[0].note_count, 2);
  assert.deepEqual(recs[0].tags, ["Macro", "Rates"]);
  assert.equal(recs[0].lead.id, "org/p:note/exec");
});

test("buildNoteCollections orders members by explicit order, then .md before .ipynb with natural numeric sort", () => {
  const cols = buildNoteCollections([
    note({ id: "org/p:note/nb", collection: "report", name: "EDGAR Notebook", format: "notebook", location: { path: "./nb.ipynb" } }),
    note({ id: "org/p:note/p10", collection: "report", name: "Part 10: Fiscal", location: { path: "./p10.md" } }),
    note({ id: "org/p:note/p2", collection: "report", name: "Part 2: Inflation", location: { path: "./p2.md" } }),
    note({ id: "org/p:note/exec", collection: "report", name: "Executive Summary", lead: true, location: { path: "./exec.md" } }),
    note({ id: "org/p:note/pinned", collection: "report", name: "Z Appendix Pinned First", order: 1, location: { path: "./z.md" } }),
  ]);
  assert.deepEqual(
    cols[0].items.map((x) => x.id),
    ["org/p:note/exec", "org/p:note/pinned", "org/p:note/p2", "org/p:note/p10", "org/p:note/nb"],
  );
});
