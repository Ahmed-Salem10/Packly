import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { CategoryCarousel } from "./CategoryCarousel";
import { CATEGORIES } from "./categories";

// Every file under public/ (Vite glob at test time; the keys are the paths).
const PUBLIC_FILES = Object.keys(import.meta.glob("../../../public/**/*", { query: "?url" }));

function renderCarousel() {
  return render(
    <MemoryRouter>
      <div dir="rtl">
        <CategoryCarousel />
      </div>
    </MemoryRouter>,
  );
}

describe("landing categories", () => {
  it("shows every packaging type of the vocabulary once, with its Arabic label", () => {
    expect(Object.fromEntries(CATEGORIES.map((c) => [c.type, c.label]))).toEqual({
      box: "علب كرتون",
      bag: "أكياس ورقية",
      cup: "أكواب",
      food_wrap: "ورق تغليف غذائي",
      flexible_packaging: "تغليف مرن",
    });
  });

  it("ships no photograph: the only raster images are Packly's own logo", () => {
    expect(PUBLIC_FILES.length).toBeGreaterThan(0);
    const raster = PUBLIC_FILES.filter((f) => !f.endsWith(".svg"));
    expect(raster.filter((f) => !/\/public\/images\/brand\/packly-logo-(40|80|120)\.png$/.test(f))).toEqual([]);
  });
});

describe("CategoryCarousel", () => {
  it("renders one drawn card per packaging type, linked to registration", () => {
    const { container } = renderCarousel();
    const region = screen.getByRole("region", { name: "استكشف فئات التغليف" });
    const items = within(region).getAllByRole("listitem");
    expect(items).toHaveLength(CATEGORIES.length);
    items.forEach((li, i) => {
      const link = within(li).getByRole("link");
      expect(link).toHaveTextContent(CATEGORIES[i]?.label ?? "missing");
      expect(link).toHaveAttribute("href", "/register");
      // The drawing decorates a named link; more than its shadow is drawn.
      const art = li.querySelector("svg");
      expect(art).toHaveAttribute("aria-hidden", "true");
      expect(art?.children.length).toBeGreaterThan(1);
    });
    expect(container.querySelectorAll("img")).toHaveLength(0);
  });

  it("has named round controls for the list, scrolling toward the end in RTL", () => {
    renderCarousel();
    const list = screen.getByRole("list");
    const previous = screen.getByRole("button", { name: "الفئات السابقة" });
    const next = screen.getByRole("button", { name: "الفئات التالية" });
    for (const button of [previous, next]) expect(button).toHaveAttribute("aria-controls", list.id);
    expect(previous).toBeDisabled(); // at the start

    // Give the list room to scroll, then page forward.
    Object.defineProperty(list, "scrollWidth", { configurable: true, value: 1500 });
    Object.defineProperty(list, "clientWidth", { configurable: true, value: 600 });
    const scrollBy = vi.fn<(options: ScrollToOptions) => void>();
    list.scrollBy = scrollBy as typeof list.scrollBy;
    fireEvent.scroll(list);
    expect(next).toBeEnabled();
    fireEvent.click(next);
    expect(scrollBy).toHaveBeenCalledTimes(1);
    expect(scrollBy.mock.calls[0]?.[0].left).toBeLessThan(0); // leftward: the end of an RTL row
  });

  it("has no serious axe violations", async () => {
    const { container } = renderCarousel();
    await expectNoSeriousAxeViolations(container);
  });
});
