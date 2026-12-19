import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { CategoryCarousel } from "./CategoryCarousel";
import { CATEGORY_CARDS, CATEGORY_IMAGE_DIR, IMAGE_SOURCES, PACKAGING_TYPES, imageSrc } from "./categoryImages";

// Every image shipped in public/images/landing/categories, as data URLs
// (Vite glob at test time): the keys prove a file exists, the URL gives its
// type and size.
const SHIPPED = import.meta.glob<string>("../../../public/images/landing/categories/*", {
  query: "?inline",
  import: "default",
  eager: true,
});
const shippedByName = new Map(Object.entries(SHIPPED).map(([key, url]) => [key.split("/").pop() ?? key, url]));

function renderCarousel() {
  return render(
    <MemoryRouter>
      <div dir="rtl">
        <CategoryCarousel />
      </div>
    </MemoryRouter>,
  );
}

describe("category image mapping", () => {
  it("gives every packaging type of the vocabulary at least one photographed card", () => {
    for (const type of PACKAGING_TYPES) {
      expect(
        CATEGORY_CARDS.some((c) => c.type === type),
        type,
      ).toBe(true);
    }
  });

  it("has a real image file for every card, the paper bag included", () => {
    expect(new Set(CATEGORY_CARDS.map((c) => c.id)).size).toBe(CATEGORY_CARDS.length);
    for (const item of CATEGORY_CARDS) {
      const src = imageSrc(item);
      expect(src).toBe(`${CATEGORY_IMAGE_DIR}/${item.id}.webp`);
      const url = shippedByName.get(`${item.id}.webp`);
      expect(url, `${item.id}.webp is missing`).toBeDefined();
      // A WebP image, small enough for a card (400x400 at ~10-30 KB).
      expect(url?.startsWith("data:image/webp;base64,"), item.id).toBe(true);
      const bytes = ((url?.length ?? 0) - "data:image/webp;base64,".length) * 0.75;
      expect(bytes, item.id).toBeLessThan(60_000);
    }
  });

  it("uses the vocabulary's Arabic labels, exactly", () => {
    const byType = new Map(CATEGORY_CARDS.map((c) => [c.type, c.label]));
    expect(Object.fromEntries(byType)).toEqual({
      box: "علب كرتون",
      bag: "أكياس ورقية",
      cup: "أكواب",
      food_wrap: "ورق تغليف غذائي",
      flexible_packaging: "تغليف مرن",
    });
  });

  it("records the source and rights status of every image, one distinct photograph per card", () => {
    expect(Object.keys(IMAGE_SOURCES).sort()).toEqual(CATEGORY_CARDS.map((c) => c.id).sort());
    const sources = Object.values(IMAGE_SOURCES).map((s) => s.source);
    expect(new Set(sources).size).toBe(sources.length);
    // No image is treated as licensed: each is marked for a licence or a replacement.
    for (const entry of Object.values(IMAGE_SOURCES)) expect(["purchase-required", "unverified"]).toContain(entry.rights);
    expect(IMAGE_SOURCES["bag-1"]?.rights).toBe("purchase-required");
  });

  it("ships no image that no card uses", () => {
    const used = new Set(CATEGORY_CARDS.map((c) => `${c.id}.webp`));
    expect([...shippedByName.keys()].filter((f) => !used.has(f))).toEqual([]);
    expect(shippedByName.size).toBe(CATEGORY_CARDS.length);
  });
});

describe("CategoryCarousel", () => {
  it("renders one photographed card per mapping entry, labelled with its packaging type", () => {
    const { container } = renderCarousel();
    const region = screen.getByRole("region", { name: "استكشف فئات التغليف" });
    const items = within(region).getAllByRole("listitem");
    expect(items).toHaveLength(CATEGORY_CARDS.length);
    items.forEach((li, i) => {
      const item = CATEGORY_CARDS[i];
      expect(within(li).getByRole("link")).toHaveTextContent(item?.label ?? "missing");
      expect(li.querySelector("img")).toHaveAttribute("src", item ? imageSrc(item) : "missing");
    });
    // Every card has a photograph: no empty tiles.
    expect(container.querySelectorAll("li img")).toHaveLength(items.length);
  });

  it("shows the paper-bag card with its photograph", () => {
    renderCarousel();
    const bag = screen.getByRole("link", { name: "أكياس ورقية" });
    expect(bag.querySelector("img")).toHaveAttribute("src", `${CATEGORY_IMAGE_DIR}/bag-1.webp`);
  });

  it("loads images lazily, as decoration of a named link", () => {
    const { container } = renderCarousel();
    for (const img of container.querySelectorAll("img")) {
      expect(img).toHaveAttribute("alt", "");
      expect(img).toHaveAttribute("loading", "lazy");
      expect(img).toHaveAttribute("width", "400");
    }
    for (const link of within(screen.getByRole("list")).getAllByRole("link")) {
      expect(link).toHaveAttribute("href", "/register");
    }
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
