import { useEffect, useRef, type CSSProperties } from "react";
import { fit, onPrint } from "../paper";

const SIZE = ["--w", "--h", "--fit"];

/** A chart as its file has it, in a frame that runs its scripts apart from the page. On paper it is set smaller, whole: its scripts do not know that it is printed. */
export function ChartFrame({ src, title, height }: { src: string; title: string; height: number }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(
    () =>
      onPrint(
        () => {
          const [w, h] = [box.current?.clientWidth, box.current?.clientHeight];
          if (!w || !h) return;
          [`${w}px`, `${h}px`, String(fit(w, h))].forEach((value, i) => box.current!.style.setProperty(SIZE[i], value));
          box.current!.dataset.onPaper = "";
        },
        () => {
          SIZE.forEach((name) => box.current?.style.removeProperty(name));
          delete box.current?.dataset.onPaper;
        },
      ),
    [],
  );
  return (
    <div ref={box} className="cb-framed" style={{ "--tall": `${height}px` } as CSSProperties}>
      <iframe src={src} title={title} sandbox="allow-scripts" className="cb-chart-frame h-full w-full rounded-lg" />
    </div>
  );
}
