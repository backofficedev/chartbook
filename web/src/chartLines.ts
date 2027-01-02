// What a chart written as text is drawn from (chartbook.chartwords), as its page and the site's search say it. Pure, tested by Node (test/chartLines.test.ts).

/** A line as its entry has it: its key, the column or the formula it is drawn from, and the label and the unit its entry gives it. */
export type ChartLine = { key: string; column?: string; formula?: string; label?: string; unit?: string };
type Drawn = { lines?: unknown; traces?: unknown; bands?: unknown; caption?: unknown };

const list = (v: unknown): any[] => (Array.isArray(v) ? v : []);
const text = (v: unknown): string => (typeof v === "string" ? v.trim() : "");

/** Each line by the name it is drawn with, and what it is made from where its name does not say it: a formula always, with the unit its entry gives. */
export function linesDrawn(r: Drawn): { name: string; of?: string; unit?: string }[] {
  const [lines, traces] = [list(r.lines) as ChartLine[], list(r.traces)];
  return lines.map((line, i) => {
    const name = (traces.length === lines.length && text(traces.at(i))) || text(line.label) || line.key;
    const of = text(line.formula) || text(line.column);
    return { name, ...(of && of !== name && { of }), ...(text(line.formula) && text(line.unit) && { unit: text(line.unit) }) };
  });
}

/** What of a chart a search reads, each once: its note, the labels of its bands, the names of its lines, and what each is drawn from (`words_of` in src/chartbook/chartwords.py). */
export function chartWords(r: Drawn): string[] {
  const said = [r.caption, ...list(r.bands), ...list(r.traces), ...list(r.lines).flatMap((line) => [line?.label, line?.formula || line?.column])];
  return [...new Set(said.map(text).filter(Boolean))];
}
