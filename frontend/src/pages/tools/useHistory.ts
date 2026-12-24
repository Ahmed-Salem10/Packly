import { useCallback, useState } from "react";

interface History<T> {
  past: T[];
  present: T;
  future: T[];
  key: string | undefined;
}
const LIMIT = 100;

/** Undo and redo. Changes in a row with the same key (a drag, typing) are one step. */
export function useHistory<T>(initial: T | (() => T)) {
  const [state, setState] = useState<History<T>>(() => ({
    past: [], present: initial instanceof Function ? initial() : initial, future: [], key: undefined,
  }));
  const set = useCallback((next: T, key?: string) => {
    setState((s) => {
      if (next === s.present) return s;
      const joins = key !== undefined && key === s.key;
      return { past: joins ? s.past : [...s.past, s.present].slice(-LIMIT), present: next, future: [], key };
    });
  }, []);
  const undo = useCallback(() => {
    setState((s) => {
      const previous = s.past.at(-1);
      if (previous === undefined) return s;
      return { past: s.past.slice(0, -1), present: previous, future: [s.present, ...s.future], key: undefined };
    });
  }, []);
  const redo = useCallback(() => {
    setState((s) => {
      const [next, ...future] = s.future;
      if (next === undefined) return s;
      return { past: [...s.past, s.present], present: next, future, key: undefined };
    });
  }, []);
  return { value: state.present, set, undo, redo, canUndo: state.past.length > 0, canRedo: state.future.length > 0 };
}
