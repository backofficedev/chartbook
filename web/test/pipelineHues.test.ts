import assert from "node:assert/strict";
import { test } from "node:test";
import { HUES, hueOf, huesOf } from "../src/pipelineHues.ts";

const made = (id: string, ...days: string[]) => ({ id, snapshots: days.map((d) => ({ made_at: `${d}T09:00:00Z` })) });
const ids = Array.from({ length: 60 }, (_, i) => `acme/project_${i}`);

test("the hue an ID asks for is the ID's alone, and all eight are asked for", () => {
  assert.equal(hueOf("acme/rates"), hueOf("acme/rates"));
  const asked = new Set(ids.map(hueOf));
  assert.deepEqual([...asked].sort(), Array.from({ length: HUES }, (_, i) => i));
});

test("a project added to a catalog changes the hue of none that was there", () => {
  // Added last, whatever its ID and wherever the catalog lists it
  for (let n = 1; n < 30; n++) {
    const were = ids.slice(0, n).map((id, i) => made(id, `2026-02-${String(1 + (i % 28)).padStart(2, "0")}`));
    const before = huesOf(were);
    for (const added of ["aaa/first", "acme/rates", "zzz/last"]) {
      const after = huesOf([made(added, "2026-11-01"), ...were]);
      for (const p of were) assert.equal(after.get(p.id), before.get(p.id), `${added} changed ${p.id}, of ${n}`);
    }
  }
});

test("up to eight pipelines have a hue each", () => {
  for (let at = 0; at + HUES <= ids.length; at++) {
    const eight = ids.slice(at, at + HUES).map((id) => made(id, "2026-02-01"));
    assert.equal(new Set(huesOf(eight).values()).size, HUES);
  }
});

test("past eight, as many pipelines have one hue as another", () => {
  for (let at = 0; at < 20; at++) {
    for (const n of [9, 12, 16, 18, 40]) {
      const having = new Array(HUES).fill(0);
      for (const hue of huesOf(ids.slice(at, at + n).map((id) => made(id, "2026-02-01"))).values()) having[hue]++;
      assert.ok(Math.max(...having) - Math.min(...having) <= 1, `${n} pipelines: ${having}`);
    }
  }
});

test("the order a site lists its pipelines in changes nothing, nor does a newer snapshot of one", () => {
  const listed = ids.slice(0, 6).map((id, i) => made(id, `2026-03-0${i + 1}`));
  const hues = huesOf(listed);
  assert.deepEqual(new Map([...huesOf([...listed].reverse())].sort()), new Map([...hues].sort()));
  const newer = listed.map((p, i) => (i ? p : made(p.id, "2026-12-01", "2026-03-01")));
  assert.deepEqual(huesOf(newer), hues);
});

test("a pipeline with no snapshot comes after those that have one", () => {
  const same = ids.filter((id) => hueOf(id) === hueOf(ids[0])).slice(0, 2);
  const hues = huesOf([{ id: same[0] }, made(same[1], "2026-02-01")]);
  assert.equal(hues.get(same[1]), hueOf(same[1]));
  assert.notEqual(hues.get(same[0]), hues.get(same[1]));
});
