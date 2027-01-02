// How much room the words round a chart take, so that none of them lies on another: its title, its legend and the units
// of its axes. Plotly lays each of them out by itself, and does not know of the others. Both pages of a chart lay them
// out by this: its own (chartbook.textcharts writes this file into it) and the React site's (web/src/components/Plot.tsx).

/** The size of each kind of words in pixels, and how high a row is in parts of that, as Plotly sets it. */
export const SIZES = { title: 17, legend: 12, unit: 12 };
const ROW = 1.3;
/** What a legend's entry has beside its name: its sign, and what Plotly leaves free round both. */
const SIGN = 40;
const GAP = 5;

/**
 * A text in rows that are at most so wide, broken between its words, and a word that is wider alone within it.
 * @param {string} text
 * @param {number} width
 * @param {(row: string) => number} wide
 * @returns {string[]}
 */
export function rowsOf(text, width, wide) {
  /** @type {string[]} */
  const rows = [];
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const longer = rows.length ? `${rows[rows.length - 1]} ${word}` : word;
    if (rows.length && wide(longer) <= width) {
      rows[rows.length - 1] = longer;
      continue;
    }
    let row = "";
    for (const letter of word) {
      if (row && wide(row + letter) > width) {
        rows.push(row);
        row = "";
      }
      row += letter;
    }
    rows.push(row);
  }
  return rows;
}

/**
 * The words in rows, and how high each kind of them is, over a drawing that is *room* pixels wide.
 * @param {{ title?: string, names?: string[], units?: string[], under?: string }} words its title, the names in its legend (none where it has no legend), what stands over its left and its right axis, and what stands under it
 * @param {number} room
 * @param {(text: string, size: number) => number} wide how many pixels wide a text is in letters of a size
 */
export function keepApart({ title = "", names = [], units = [], under = "" }, room, wide) {
  const width = Math.max(room, 60);
  const rows = (/** @type {string} */ text, /** @type {number} */ size, /** @type {number} */ within) => rowsOf(text, within, (row) => wide(row, size));
  const high = (/** @type {number} */ count, /** @type {number} */ size) => (count ? Math.ceil(count * size * ROW) : 0);

  const head = rows(title, SIZES.title, width);
  // Two pixels to spare in each name: a browser measures a text a little differently in a drawing
  const entries = names.map((name) => rows(name, SIZES.legend, width - SIGN - GAP - 2));
  const wides = entries.map((entry) => SIGN + 2 + Math.max(0, ...entry.map((row) => wide(row, SIZES.legend))));
  // As Plotly has it: all in one row where there is room, and else in columns as wide as the widest of them
  const columns = wides.reduce((all, one) => all + one + GAP, 0) < width ? entries.length : Math.max(1, Math.floor((width + GAP - 1) / (Math.max(0, ...wides) + GAP)));
  let legend = entries.length ? 2 * GAP : 0;
  for (let at = 0; at < entries.length; at += columns) legend += 3 + Math.max(16, ...entries.slice(at, at + columns).map((entry) => entry.length * SIZES.legend * ROW));

  // Two units in one row, and where there is no room for both, the longer one in rows beside the other
  const [left = "", right = ""] = units;
  const both = [left, right].map((text) => wide(text, SIZES.unit));
  const [least, most] = [Math.min(...both), (width - 16) / 2];
  const said = left && right && both[0] + both[1] + 16 > width
    ? [left, right].map((text, i) => rows(text, SIZES.unit, both[i] <= most ? both[i] : Math.max(most, width - 16 - least)))
    : [left, right].map((text) => rows(text, SIZES.unit, width));
  return {
    title: head, names: entries, units: said, under: rows(under, SIZES.unit, width),
    high: { title: high(head.length, SIZES.title), legend: Math.ceil(legend), units: high(Math.max(...said.map((one) => one.length)), SIZES.unit) },
  };
}
