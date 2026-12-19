import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

/** Which screen `/` and the guarded routes show for each session state. */
const auth = vi.hoisted(() => ({ status: "signed_out", expired: false, loggedOut: false }));
vi.mock("../auth/AuthProvider", () => ({ useAuth: () => auth }));
vi.mock("./useMe", () => ({ useMe: () => ({ data: undefined, isError: false }) }));
vi.mock("./AppShell", () => ({ AppShell: () => <p>app shell</p> }));

const { Protected } = await import("./Protected");

function at(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<Protected />}>
          <Route index element={<p>home</p>} />
          <Route path="o/:orgId" element={<p>org</p>} />
        </Route>
        <Route path="/login" element={<p>login page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("Protected: the public landing page", () => {
  beforeEach(() => {
    Object.assign(auth, { status: "signed_out", expired: false, loggedOut: false });
  });

  it("shows the landing page at / to signed-out visitors", async () => {
    at("/");
    expect(await screen.findByRole("heading", { level: 1, name: /كل احتياجات التغليف/ })).toBeInTheDocument();
  });

  it("still sends signed-out visitors of other routes to sign-in", () => {
    at("/o/1");
    expect(screen.getByText("login page")).toBeInTheDocument();
  });

  it("sends this tab to sign-in right after its own logout", () => {
    auth.loggedOut = true;
    at("/");
    expect(screen.getByText("login page")).toBeInTheDocument();
  });

  it("never shows the landing page to a signed-in user", () => {
    auth.status = "signed_in";
    at("/");
    expect(screen.queryByRole("heading", { level: 1, name: /كل احتياجات التغليف/ })).toBeNull();
  });
});
