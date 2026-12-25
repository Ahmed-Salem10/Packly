import { useLayoutEffect, useSyncExternalStore } from "react";

export type Theme = "light" | "dark";

const KEY = "packly-theme";
const listeners = new Set<() => void>();
// Pages drawn in one theme only (the public landing page, the brand starter).
let fixed: Theme[] = [];
// Light is the product's look; dark is a choice the person makes.
let theme: Theme = read();

function read(): Theme {
  try {
    return localStorage.getItem(KEY) === "dark" ? "dark" : "light";
  } catch {
    return "light"; // storage is blocked: the choice lasts for this visit
  }
}

function apply(): void {
  document.documentElement.dataset.theme = fixed.at(-1) ?? theme;
}

/** Before the first render, so a dark page never flashes light. */
export function startTheme(): void {
  apply();
  // Another tab changed it.
  window.addEventListener("storage", (e) => {
    if (e.key === KEY || e.key === null) change(read());
  });
}

function change(next: Theme): void {
  theme = next;
  apply();
  listeners.forEach((l) => { l(); });
}

export function setTheme(next: Theme): void {
  try {
    localStorage.setItem(KEY, next);
  } catch {
    // As above.
  }
  change(next);
}

export function useTheme(): Theme {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => theme,
  );
}

function useOnly(only: Theme): void {
  useLayoutEffect(() => {
    fixed = [...fixed, only];
    apply();
    return () => {
      const at = fixed.lastIndexOf(only);
      fixed = fixed.filter((_, i) => i !== at);
      apply();
    };
  }, [only]);
}
export const useLightOnly = () => { useOnly("light"); };
export const useDarkOnly = () => { useOnly("dark"); };
