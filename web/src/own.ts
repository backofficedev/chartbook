/**
 * What an object of the site's data holds under a name, by its own keys alone. A column, a tag or a page may be called
 * `constructor` or `toString`, which every object has from Object.prototype: read as `map[name]`, a dataset with such a
 * column stopped its whole page. test/own.test.ts finds a new `map[name]`.
 */
export function own<T>(map: { readonly [name: string]: T } | null | undefined, name: string | undefined): T | undefined {
  return map != null && name !== undefined && Object.hasOwn(map, name) ? map[name] : undefined;
}
