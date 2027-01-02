// The picture that a chart's page downloads: the drawing, with its title over it and its note and sources under it, as
// the page and a paper have them. On a slide or in a mail nothing else says what it shows.
import type { PlotFigure } from "./plotTheme";

/** What stands around a chart on its page: its title, and under it its note and the line of its sources. */
export type Words = { title?: string; note?: string; sources?: string };

const [EDGE, SCALE] = [16, 2];
const LOOK = { title: { size: 17, weight: 600, ink: "#141413", row: 23 }, under: { size: 12, weight: 400, ink: "#52514e", row: 17 } };

/** A file's name that a person knows the chart by: its title, without what Windows, a Mac or a shell takes for more than a name. */
export function pictureName(title: string | undefined): string {
  const plain = (title ?? "").replace(/[\\/:*?"<>|\p{Cc}\p{Cf}]+/gu, " ").replace(/\s+/g, " ").trim().slice(0, 100).replace(/^[. ]+|[. ]+$/g, "");
  return `${plain || "chart"}.png`;
}

/** A text in rows that are at most so wide, broken between its words. */
export function rowsOf(text: string, width: number, wide: (row: string) => number): string[] {
  const rows: string[] = [];
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const longer = rows.length ? `${rows.at(-1)} ${word}` : word;
    if (rows.length && wide(longer) <= width) rows[rows.length - 1] = longer;
    else rows.push(word);
  }
  return rows;
}

/** Downloads *picture*, drawn so many pixels wide and high, with its words around it. */
export async function savePicture(picture: PlotFigure, width: number, height: number, words: Words) {
  const drawing = new Image();
  drawing.src = await window.Plotly.toImage(picture, { format: "png", scale: SCALE, width, height });
  await drawing.decode();
  const canvas = document.createElement("canvas");
  const on = canvas.getContext("2d")!;
  const family = getComputedStyle(document.body).fontFamily;
  const set = (look: (typeof LOOK)["title"], text: string | undefined) => {
    on.font = `${look.weight} ${look.size}px ${family}`;
    return text ? rowsOf(text, width - 2 * EDGE, (row) => on.measureText(row).width).map((row) => ({ row, look })) : [];
  };
  const over = set(LOOK.title, words.title);
  const under = [...set(LOOK.under, words.note && `Note: ${words.note}`), ...set(LOOK.under, words.sources)];
  const [top, bottom] = [over, under].map((rows) => rows.reduce((high, { look }) => high + look.row, rows.length ? EDGE : 0));
  canvas.width = width * SCALE;
  canvas.height = (top + height + bottom) * SCALE;
  on.scale(SCALE, SCALE);
  on.fillStyle = "#ffffff";
  on.fillRect(0, 0, width, top + height + bottom);
  on.drawImage(drawing, 0, top, width, height);
  for (const [rows, from] of [[over, EDGE], [under, top + height]] as const)
    rows.forEach(({ row, look }, i) => {
      on.font = `${look.weight} ${look.size}px ${family}`;
      on.fillStyle = look.ink;
      on.fillText(row, EDGE, from + i * look.row + look.size);
    });
  const link = Object.assign(document.createElement("a"), { download: pictureName(words.title), href: canvas.toDataURL("image/png") });
  document.body.append(link);
  link.click();
  link.remove();
}
