import { useSyncExternalStore } from "react";

type Mode = "light" | "dark";
const media = window.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();

function current(): Mode {
  const t = document.documentElement.dataset.theme;
  if (t === "light" || t === "dark") return t;
  return media.matches ? "dark" : "light";
}
media.addEventListener("change", () => listeners.forEach((l) => l()));

export function setTheme(m: Mode) {
  document.documentElement.dataset.theme = m;
  try {
    localStorage.setItem("cb-theme", m);
  } catch {}
  listeners.forEach((l) => l());
}

export function useTheme(): Mode {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    current,
  );
}

/** What *read* gives while the page is in the light theme, which it is for that moment alone: nothing is painted in between. */
export function inTheLight<T>(read: () => T): T {
  const root = document.documentElement;
  const was = root.dataset.theme;
  root.dataset.theme = "light";
  try {
    return read();
  } finally {
    if (was === undefined) delete root.dataset.theme;
    else root.dataset.theme = was;
  }
}

/** The resolved value of a token, for libraries that take colours, not CSS. */
export function token(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
}
