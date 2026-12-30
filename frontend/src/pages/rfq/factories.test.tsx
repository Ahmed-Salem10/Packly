import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import type { DirectoryEntry } from "../../api/http";
import { FactoryCard } from "./FactoriesPage";

const entry = (name: string, verified: boolean): DirectoryEntry => ({
  organization_id: name,
  name,
  display_name: name,
  governorate: null,
  city: null,
  description: null,
  established_year: null,
  workforce_band: null,
  coverage: { all: false, governorates: [] },
  services: [],
  capabilities: [],
  verified,
  logo_file_id: null,
});

describe("the factory directory", () => {
  it("marks each factory as verified or not", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <ul>
            <FactoryCard factory={entry("مصنع أ", true)} />
            <FactoryCard factory={entry("مصنع ب", false)} />
          </ul>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const [first, second] = screen.getAllByRole("listitem");
    expect(within(first as HTMLElement).getByText("موثق")).toBeInTheDocument();
    expect(within(second as HTMLElement).getByText("غير موثق")).toBeInTheDocument();
    expect(within(second as HTMLElement).queryByText("موثق")).not.toBeInTheDocument();
  });

  it("opens the factory's page from its card", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/o/buyer/factories"]}>
          <Routes>
            <Route path="/o/:orgId/factories" element={<ul><FactoryCard factory={entry("f1", false)} /></ul>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("link", { name: "f1" })).toHaveAttribute("href", "/o/buyer/factories/f1");
  });
});
