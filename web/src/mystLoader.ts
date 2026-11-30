import { useEffect, useState } from "react";
import { loadScript } from "./data";

type MystModule = typeof import("./myst");
declare global {
  interface Window {
    CBMyst?: MystModule;
  }
}

let pending: Promise<MystModule> | null = null;

/** The MyST module: its own script in a built site, a plain import while developing. */
export function loadMyst(): Promise<MystModule> {
  if (window.CBMyst) return Promise.resolve(window.CBMyst);
  pending ??= import.meta.env.DEV ? import("./myst") : loadScript("./vendor/myst.js").then(() => window.CBMyst!);
  return pending;
}

export function useMyst(): MystModule | null {
  const [m, setM] = useState<MystModule | null>(window.CBMyst ?? null);
  useEffect(() => {
    if (!m) loadMyst().then(setM);
  }, [m]);
  return m;
}
