import { useMemo } from "react";
import { useMyst } from "../mystLoader";
import { plain } from "../search";
import { A_FORMULA, decodeReferences, mathParts } from "../text";
import { MathRun } from "./Embeds";

function Formula({ tex }: { tex: string }) {
  const myst = useMyst();
  return myst ? <MathRun tex={tex} render={myst.renderMath} /> : <>{A_FORMULA}</>;
}

// a formula is a box, and a line may break after one: what closes its sentence stays beside it
const CLOSING = /^[.,;:!?)\]]+/;

/**
 * A description or a claim as one line of words, its markup taken out and its formulas drawn. What draws them is
 * loaded for the first formula met, and until then each is said to be one. The words are text and a formula is
 * KaTeX's output rebuilt (MathRun), so a store's are as safe here as on their page.
 */
export function Words({ text }: { text: string }) {
  const parts = useMemo(() => mathParts(plain(text)).map((p) => (p.t === "math" ? p : { ...p, v: decodeReferences(p.v) })), [text]);
  const closing = (i: number) => (parts[i]?.t === "text" ? (CLOSING.exec(parts[i].v)?.[0] ?? "") : "");
  return (
    <>
      {parts.map((p, i) =>
        p.t === "math" ? (
          <span key={i} className="whitespace-nowrap">
            <Formula tex={p.v} />
            {closing(i + 1)}
          </span>
        ) : (
          <span key={i}>{i ? p.v.slice(closing(i).length) : p.v}</span>
        ),
      )}
    </>
  );
}
