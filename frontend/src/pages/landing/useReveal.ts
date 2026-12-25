import type { RefObject } from "react";
import { useEffect } from "react";

/**
 * The children of every `[data-reveal]` spring up once, in turn, as it comes
 * into view. Movement only, never fading, so the text is always readable.
 */
export function useReveal(root: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    if (!root.current || typeof IntersectionObserver === "undefined" || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const observer = new IntersectionObserver((entries) => {
      for (const { target, isIntersecting } of entries) {
        if (!isIntersecting) continue;
        observer.unobserve(target);
        [...target.children].forEach((child, i) => {
          child.animate([{ transform: "translateY(36px) scale(.96)" }, { transform: "none" }], { duration: 600, delay: i * 90, easing: "cubic-bezier(.34,1.56,.64,1)", fill: "backwards" });
        });
      }
    });
    root.current.querySelectorAll("[data-reveal]").forEach((el) => { observer.observe(el); });
    return () => { observer.disconnect(); };
  }, [root]);
}
