// Whether a model's data has moved since it was trained, and what its badge says of it. No page here: tested on its own.
import { own } from "./own.ts";

/** Of a model's record, what this reads (data.Rec). */
interface Model {
  pipeline?: string;
  inputs?: string[];
  [k: string]: any;
}
type Get = (id: string) => Model | undefined;

/**
 * The inputs of a model that are not what it was trained on any more, by ID; undefined where that is not known of
 * one of them, and nothing moved that is: then a page does not call the model up to date (Sphinx's says nothing either).
 *
 * What it was trained on is in `trained_with`, by the name its lockfile gives an input. Against that goes what the
 * site shows of the input: in a catalog the newest snapshot's, which its pipeline may not have pinned yet.
 */
export function movedInputs(r: Model, get: Get): string[] | undefined {
  const inputs: string[] = r.inputs ?? [];
  const keyed = trainedWith(r, get);
  const stale = new Set((r.stale_inputs ?? []) as string[]);
  const moved: string[] = [];
  let unknown = !inputs.length;
  for (const id of inputs) {
    const [key, then] = keyed.get(id) ?? [];
    const now = get(id)?.content_hash ?? own((r.inputs_now ?? {}) as Record<string, unknown>, key ?? id) ?? own((r.pinned_inputs ?? {}) as Record<string, unknown>, id);
    if ((key != null && stale.has(key)) || (then && now && then !== now)) moved.push(id);
    else if (!then || !now) unknown = true;
  }
  return moved.length || !unknown ? moved : undefined;
}

/** A model's inputs by their ID in this site: the name its lockfile gives each, and the hash it had when the model was trained. */
export function trainedWith(r: Model, get: Get): Map<string, [string, string]> {
  const found = new Map<string, [string, string]>();
  const dependencies = ((r.pipeline && get(r.pipeline)?.dependencies) || []) as { id: string; key?: string }[];
  for (const [key, then] of Object.entries((r.trained_with ?? {}) as Record<string, string>)) {
    const at = key.lastIndexOf(":");
    const owner = at < 0 ? r.pipeline : (dependencies.find((d) => (d.key ?? d.id) === key.slice(0, at))?.id ?? key.slice(0, at));
    found.set(`${owner}:${key.slice(at + 1)}`, [key, then]);
  }
  return found;
}

/** Whether the site has no page of an input, so that it is compared with the version its lockfile pins: a project's own site knows no newer one. */
export function heldToPins(r: Model, get: Get): boolean {
  return (r.inputs ?? []).some((id) => !get(id)?.content_hash);
}

/**
 * What a model's badge says of the data it was trained on: undefined where nothing is known, and then there is no badge.
 * `pinned` is heldToPins: the catalog may know of a newer snapshot, so the words claim no more than the site can tell.
 */
export function trainingWords(moved: string[] | undefined, pinned = false): string | undefined {
  if (!moved) return undefined;
  if (!moved.length) return pinned ? "Up to date with the data it pins" : "Up to date with its data";
  return `Out of date: ${moved.length === 1 ? "1 input has" : `${moved.length} inputs have`} changed since`;
}
