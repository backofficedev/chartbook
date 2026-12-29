// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { heldToPins, movedInputs, trainedWith, trainingWords } from "../src/training.ts";

// A catalog: the model's pipeline pins the first snapshot of two others, known there as `rates` and by its ID
const site: Record<string, any> = {
  "acme/model": { id: "acme/model", dependencies: [{ id: "acme/rates", key: "rates" }, { id: "acme/prices" }] },
  "acme/rates:treasury": { content_hash: "sha256:a" },
  "acme/prices:cpi": { content_hash: "sha256:b" },
  "acme/model:own": { content_hash: "sha256:c" },
};
const get = (id: string) => site[id];
const model = {
  pipeline: "acme/model",
  inputs: ["acme/rates:treasury", "acme/prices:cpi", "acme/model:own"],
  trained_with: { "rates:treasury": "sha256:a", "acme/prices:cpi": "sha256:b", own: "sha256:c" },
  stale_inputs: [],
};

test("a model is up to date where each input is known, and is what it was trained on", () => {
  assert.deepEqual([...trainedWith(model, get).keys()], model.inputs);
  assert.deepEqual(movedInputs(model, get), []);
  assert.equal(trainingWords([]), "Up to date with its data");
});

test("a newer snapshot of an input is a change since, though its pipeline has not pinned it", () => {
  // found 2026-12-29: the catalog called such a model up to date with its data, in green
  const moved = { ...model, trained_with: { ...model.trained_with, "rates:treasury": "sha256:old", "acme/prices:cpi": "sha256:older" } };
  assert.deepEqual(movedInputs(moved, get), ["acme/rates:treasury", "acme/prices:cpi"]);
  assert.equal(trainingWords(["x"]), "Out of date: 1 input has changed since");
  assert.equal(trainingWords(["x", "y"]), "Out of date: 2 inputs have changed since");
});

test("where nothing recorded what a model was trained on, nothing is said of it", () => {
  assert.equal(movedInputs({ ...model, trained_with: undefined }, get), undefined);
  assert.equal(movedInputs({ ...model, trained_with: { own: "sha256:c" } }, get), undefined, "one of three is known");
  assert.equal(movedInputs({ pipeline: "acme/model" }, get), undefined, "no inputs named");
  assert.equal(trainingWords(undefined), undefined);
});

test("on a pipeline's own site another's data is what the lockfile pins", () => {
  const alone = (id: string) => (id === "acme/rates:treasury" || id === "acme/prices:cpi" ? undefined : site[id]);
  const pinned = { "acme/rates:treasury": "sha256:a", "acme/prices:cpi": "sha256:b" };
  assert.deepEqual(movedInputs({ ...model, pinned_inputs: pinned }, alone), []);
  // found 2026-12-29: it said "Up to date with its data" while the catalog, which knew of a newer snapshot, said "Out of date"
  assert.equal(trainingWords([], heldToPins(model, alone)), "Up to date with the data it pins");
  assert.equal(heldToPins(model, get), false);
  assert.deepEqual(movedInputs({ ...model, pinned_inputs: { ...pinned, "acme/prices:cpi": "sha256:n" }, stale_inputs: ["acme/prices:cpi"] }, alone), ["acme/prices:cpi"]);
});
