import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { LandingPage } from "./LandingPage";

function renderLanding() {
  return render(
    <MemoryRouter>
      <LandingPage />
    </MemoryRouter>,
  );
}

describe("LandingPage", () => {
  it("has exactly one h1, with the hero headline", () => {
    renderLanding();
    const h1 = screen.getAllByRole("heading", { level: 1 });
    expect(h1).toHaveLength(1);
    expect(h1[0]).toHaveTextContent("كل احتياجات التغليف في مكان واحد");
  });

  it("sets an Arabic document title", () => {
    renderLanding();
    expect(document.title).toContain("كل احتياجات التغليف");
  });

  it("links sign-in and registration to the existing routes", () => {
    renderLanding();
    const header = screen.getByRole("banner");
    expect(within(header).getByRole("link", { name: "تسجيل الدخول" })).toHaveAttribute("href", "/login");
    expect(within(header).getByRole("link", { name: "إنشاء حساب" })).toHaveAttribute("href", "/register");
    const ctas = screen.getAllByRole("link", { name: /ابدأ طلب عرض سعر/ });
    expect(ctas.length).toBeGreaterThan(0);
    for (const cta of ctas) expect(cta).toHaveAttribute("href", "/register");
  });

  it("sends factories to registration, then organization creation", () => {
    renderLanding();
    expect(screen.getByRole("link", { name: /سجل مصنعك الآن/ })).toHaveAttribute(
      "href",
      "/register?next=%2Forganizations%2Fnew",
    );
  });

  it("shows the packaging types of the vocabulary, each with a drawing", () => {
    renderLanding();
    const section = screen.getByRole("region", { name: "استكشف فئات التغليف" });
    const names = within(section)
      .getAllByRole("listitem")
      .map((li) => li.textContent);
    for (const label of ["علب", "أكياس", "أكواب", "ورق تغليف غذائي", "تغليف مرن"]) {
      expect(names.some((n) => n.startsWith(label))).toBe(true);
    }
    for (const li of within(section).getAllByRole("listitem")) expect(li.querySelector("svg")).not.toBeNull();
  });

  it("labels the offer comparison as an illustrative example", () => {
    renderLanding();
    const section = screen.getByRole("region", { name: "قارن عروض المصانع بسهولة" });
    expect(within(section).getByText("مثال توضيحي لطريقة مقارنة العروض")).toBeInTheDocument();
    expect(within(section).getByText(/للتوضيح فقط، ومفيهوش أسعار أو كميات أو مواعيد حقيقية/)).toBeInTheDocument();
  });

  it("shows no prices, quantities, delivery times or ratings in the example", () => {
    renderLanding();
    const section = screen.getByRole("region", { name: "قارن عروض المصانع بسهولة" });
    const text = section.textContent;
    // No digits of any script (Latin, Arabic-Indic, Persian), no currency, no stars.
    expect(text).not.toMatch(/[0-9٠-٩۰-۹]/);
    expect(text).not.toMatch(/ج\.م|جنيه|EGP|\$|★|تقييم/);
    // Every value is announced as set by the factory, not as a number.
    expect(within(section).getAllByText("يحدده المصنع في عرضه")).toHaveLength(9);
  });

  it("in-page navigation targets exist on the page", () => {
    const { container } = renderLanding();
    const anchors = [...container.querySelectorAll<HTMLAnchorElement>('a[href^="#"]')];
    expect(anchors.length).toBeGreaterThan(0);
    for (const a of anchors) {
      const id = a.hash.slice(1);
      expect(container.querySelector(`#${id}`), id).not.toBeNull();
    }
  });

  it("loads no remote resources", () => {
    const { container } = renderLanding();
    for (const el of container.querySelectorAll("[src],[href]")) {
      const url = el.getAttribute("src") ?? el.getAttribute("href") ?? "";
      expect(url, url).not.toMatch(/^(https?:)?\/\//);
    }
  });

  it("shows no photograph: only Packly's logo is a raster image", () => {
    const { container } = renderLanding();
    for (const img of container.querySelectorAll("img, source")) {
      expect(img.getAttribute("src") ?? img.getAttribute("srcset")).toMatch(/^\/images\/brand\/packly-logo-/);
    }
  });

  it("has no serious axe violations", async () => {
    const { container } = renderLanding();
    await expectNoSeriousAxeViolations(container);
  });
});
