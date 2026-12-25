import { useEffect, useRef, useState } from "react";

/** Whether an element is on screen, or (`once`) has come near it. */
export function useInView<E extends HTMLElement>(once = false): [React.RefObject<E | null>, boolean] {
  const ref = useRef<E>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver((entries) => {
      const now = entries.at(-1)?.isIntersecting ?? false;
      setSeen(now);
      if (now && once) observer.disconnect();
    }, { rootMargin: once ? "300px" : "0px" });
    observer.observe(el);
    return () => { observer.disconnect(); };
  }, [once]);
  return [ref, seen];
}
