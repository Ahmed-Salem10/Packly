import type { Doc } from "./model";

/**
 * Work that has not reached the server yet, kept on this device until it
 * does, so a closed tab or a lost connection does not lose it. It is removed
 * on every successful save and when the person signs out.
 */
export interface Draft {
  version: number;
  at: number;
  name: string;
  document: Doc;
}
export const PREFIX = "packly:design-draft:";
const KEEP_MS = 14 * 86_400_000;

export function keepDraft(designId: string, draft: Draft): void {
  try {
    localStorage.setItem(PREFIX + designId, JSON.stringify(draft));
  } catch {
    // Full or blocked storage: the page still saves to the server.
  }
}
export function dropDraft(designId: string): void {
  try {
    localStorage.removeItem(PREFIX + designId);
  } catch {
    // Nothing was kept.
  }
}
export function readDraft(designId: string): Draft | null {
  try {
    const draft = JSON.parse(localStorage.getItem(PREFIX + designId) ?? "null") as Partial<Draft> | null;
    if (typeof draft?.version !== "number" || typeof draft.at !== "number" || typeof draft.name !== "string" || !draft.document?.product) return null;
    return Date.now() - draft.at < KEEP_MS ? (draft as Draft) : null;
  } catch {
    return null;
  }
}
export function dropAllDrafts(): void {
  try {
    for (const key of Object.keys(localStorage)) if (key.startsWith(PREFIX)) localStorage.removeItem(key);
  } catch {
    // Nothing was kept.
  }
}
