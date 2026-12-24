import { useLayoutEffect, useSyncExternalStore } from "react";

export type Theme = "light" | "dark";

const KEY = "packly-theme";
const listeners = new Set<() => void>();
// Pages drawn in the brand's light colours only (the public landing page).
let lightOnly = 0;
// Dark is the product's look; light is a choice the person makes.
let theme: Theme = read();

function read(): Theme {
  try {
    return localStorage.getItem(KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark"; // storage is blocked: the choice lasts for this visit
  }
}

function apply(): void {
  document.documentElement.dataset.theme = lightOnly > 0 ? "light" : theme;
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

export function useLightOnly(): void {
  useLayoutEffect(() => {
    lightOnly += 1;
    apply();
    return () => {
      lightOnly -= 1;
      apply();
    };
  }, []);
}
