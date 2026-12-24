import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { Invitation, Me, MyInvitation, OrganizationDetail, Role } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { navFor } from "../../app/nav";
import { ME_KEY } from "../../app/useMe";
import { MY_INVITATIONS_KEY, orgInvitationsKey } from "../../features/invitations/queries";
import { orgKey } from "../../features/organizations/queries";
import { invitationLimitMessage, messageFor } from "../../lib/messages";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { MyInvitationsList, MyInvitationsPage } from "../invitations/MyInvitations";
import { InvitationsPage } from "./InvitationsPage";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const OTHER = "0190f2b4-0000-7000-8000-000000000002";
const INV = "0190f2b4-0000-7000-8000-0000000000f1";

const me: Me = {
  user: { id: "0190f2b4-0000-7000-8000-0000000000aa", name: "Ahmed", email: "ahmed@example.com", phone: null },
  memberships: [],
  staff: null,
};

function detail(role: Role): OrganizationDetail {
  return {
    organization: {
      id: ORG,
      name: "شركة النيل",
      type: "buyer",
      verified: false, logo_file_id: null,
      address: null,
      created_at: "2026-12-05T10:00:00Z",
    },
    role,
    member_count: 2,
  };
}

const pending: Invitation = {
  id: INV,
  email: "sara@example.com",
  role: "viewer",
  status: "pending",
  expires_at: "2026-12-13T10:00:00Z",
  created_at: "2026-12-06T10:00:00Z",
  invited_by: { id: me.user.id, name: "Ahmed" },
};

const mine: MyInvitation = {
  id: INV,
  organization: { id: OTHER, name: "مصنع الدلتا", type: "factory", verified: false },
  role: "member",
  invited_by_name: "Omar",
  expires_at: "2026-12-13T10:00:00Z",
  created_at: "2026-12-06T10:00:00Z",
};

function client() {
  const c = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  c.setQueryData(ME_KEY, me);
  return c;
}

function renderOwnerPage(role: Role, items: Invitation[] = [pending]) {
  const c = client();
  const list = vi.spyOn(api.invitations, "list").mockResolvedValue({ items, next_cursor: null });
  render(
    <QueryClientProvider client={c}>
      <MemoryRouter initialEntries={[`/o/${ORG}/invitations`]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail(role)} />}>
            <Route path="invitations" element={<InvitationsPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { c, list, user: userEvent.setup() };
}

function renderMine(items: MyInvitation[] = [mine]) {
  const c = client();
  const list = vi.spyOn(api.myInvitations, "list").mockResolvedValue(items);
  render(
    <QueryClientProvider client={c}>
      <MemoryRouter initialEntries={["/invitations"]}>
        <Routes>
          <Route path="/invitations" element={<MyInvitationsPage />} />
          <Route path="/o/:orgId" element={<h1>ORG HOME</h1>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { c, list, user: userEvent.setup() };
}

describe("invitation navigation and messages", () => {
  it("lists Invitations for owners only", () => {
    expect(navFor(ORG, "owner").map((i) => i.to)).toContain(`/o/${ORG}/invitations`);
    for (const role of ["member", "viewer"] as const) {
      expect(navFor(ORG, role).map((i) => i.to)).not.toContain(`/o/${ORG}/invitations`);
    }
  });

  it("keeps the owner list under the organization key and mine under /me", () => {
    expect(orgInvitationsKey(ORG).slice(0, 2)).toEqual([...orgKey(ORG)]);
    expect(MY_INVITATIONS_KEY[0]).toBe(ME_KEY[0]);
  });

  it.each([
    ["already_member", 409],
    ["invitation_pending", 409],
    ["pending_invitation_limit", 409],
    ["invitation_not_found", 404],
  ])("shows Arabic text for %s", (code, status) => {
    const text = messageFor(new ApiError(status, code, "r", null));
    expect(text).not.toContain(code);
    expect(text).toMatch(/[؀-ۿ]/);
  });

  it("explains the hourly invitation limit with the wait", () => {
    const e = new ApiError(429, "rate_limited", "r", 120);
    expect(invitationLimitMessage(e)).toBe(
      "وصلت المنشأة إلى الحد المسموح للدعوات (30 دعوة في الساعة). حاول مرة أخرى بعد 2 دقيقة.",
    );
    expect(invitationLimitMessage(new ApiError(409, "invitation_pending", "r", null))).toBeNull();
  });
});

describe("owner invitations page", () => {
  it("non-owners see an explanation and the list is never requested", async () => {
    const { list } = renderOwnerPage("member");
    expect(screen.getByText("إدارة الدعوات متاحة لمالكي المنشأة فقط.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "إرسال الدعوة" })).toBeNull();
    expect(list).not.toHaveBeenCalled();
    await expectNoSeriousAxeViolations(document.body);
  });

  it("invites with the chosen role and refreshes the list", async () => {
    const { user, c } = renderOwnerPage("owner", []);
    const create = vi.spyOn(api.invitations, "create").mockResolvedValue({ ...pending, email: "new@example.com" });
    const invalidate = vi.spyOn(c, "invalidateQueries");
    await screen.findByText("لا توجد دعوات معلقة.");
    await user.type(screen.getByLabelText("البريد الإلكتروني"), "New@Example.com");
    await user.click(screen.getByRole("radio", { name: /^مشاهدة فقط/ }));
    await user.click(screen.getByRole("button", { name: "إرسال الدعوة" }));
    await waitFor(() => {
      expect(create).toHaveBeenCalledWith(ORG, { email: "New@Example.com", role: "viewer" });
    });
    expect(await screen.findByText(/تمت دعوة new@example.com/)).toBeInTheDocument();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: orgInvitationsKey(ORG) });
    await expectNoSeriousAxeViolations(document.body);
  });

  it("validates the address before sending", async () => {
    const { user } = renderOwnerPage("owner", []);
    const create = vi.spyOn(api.invitations, "create");
    await user.type(screen.getByLabelText("البريد الإلكتروني"), "not-an-email");
    await user.click(screen.getByRole("button", { name: "إرسال الدعوة" }));
    expect(await screen.findByText("اكتب بريداً إلكترونياً صحيحاً.")).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("shows the server's refusal in Arabic", async () => {
    const { user } = renderOwnerPage("owner", []);
    vi.spyOn(api.invitations, "create").mockRejectedValue(new ApiError(409, "already_member", "r", null));
    await user.type(screen.getByLabelText("البريد الإلكتروني"), "sara@example.com");
    await user.click(screen.getByRole("button", { name: "إرسال الدعوة" }));
    expect(await screen.findByText("صاحب هذا البريد عضو في المنشأة بالفعل.")).toBeInTheDocument();
  });

  it("lists pending invitations, marks expired ones and cancels after confirming", async () => {
    const expired: Invitation = { ...pending, id: OTHER, email: "old@example.com", status: "expired" };
    const { user } = renderOwnerPage("owner", [pending, expired]);
    const list = await screen.findByRole("list", { name: "الدعوات المعلقة" });
    expect(within(list).getByText("sara@example.com")).toBeInTheDocument();
    expect(within(list).getByText("منتهية")).toBeInTheDocument();
    const cancel = vi.spyOn(api.invitations, "cancel").mockResolvedValue(undefined);
    await user.click(screen.getByRole("button", { name: "إلغاء دعوة sara@example.com" }));
    const dialog = await screen.findByRole("dialog", { name: "إلغاء الدعوة" });
    await expectNoSeriousAxeViolations(document.body);
    await user.click(within(dialog).getByRole("button", { name: "إلغاء الدعوة" }));
    await waitFor(() => {
      expect(cancel).toHaveBeenCalledWith(ORG, INV);
    });
    expect(await screen.findByText("أُلغيت دعوة sara@example.com.")).toBeInTheDocument();
  });
});

describe("my invitations page", () => {
  it("shows the organization, its verification, role and inviter", async () => {
    renderMine();
    expect(await screen.findByText("مصنع الدلتا")).toBeInTheDocument();
    expect(screen.getByText("غير موثقة")).toBeInTheDocument();
    expect(screen.getByText(/من Omar/)).toBeInTheDocument();
    await expectNoSeriousAxeViolations(document.body);
  });

  it("accepting refreshes /me and opens the organization", async () => {
    const { user, c } = renderMine();
    const invalidate = vi.spyOn(c, "invalidateQueries");
    vi.spyOn(api.myInvitations, "accept").mockResolvedValue({ organization_id: OTHER, role: "member" });
    await user.click(await screen.findByRole("button", { name: "قبول دعوة مصنع الدلتا" }));
    expect(await screen.findByRole("heading", { name: "ORG HOME" })).toBeInTheDocument();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ME_KEY });
  });

  it("a stale invitation shows the Arabic reason and refetches the list", async () => {
    const { user, list } = renderMine();
    vi.spyOn(api.myInvitations, "accept").mockRejectedValue(new ApiError(404, "invitation_not_found", "r", null));
    await user.click(await screen.findByRole("button", { name: "قبول دعوة مصنع الدلتا" }));
    expect(await screen.findByText(/هذه الدعوة لم تعد متاحة/)).toBeInTheDocument();
    await waitFor(() => {
      expect(list).toHaveBeenCalledTimes(2);
    });
  });

  it("declines only after confirming", async () => {
    const { user } = renderMine();
    const decline = vi.spyOn(api.myInvitations, "decline").mockResolvedValue(undefined);
    await user.click(await screen.findByRole("button", { name: "رفض دعوة مصنع الدلتا" }));
    const dialog = await screen.findByRole("dialog", { name: "رفض الدعوة" });
    expect(decline).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "رفض الدعوة" }));
    await waitFor(() => {
      expect(decline).toHaveBeenCalledWith(INV);
    });
  });

  it("says when there is nothing pending", async () => {
    renderMine([]);
    expect(await screen.findByText("لا توجد دعوات بانتظارك.")).toBeInTheDocument();
  });
});

// All three invitation regions must stay named regions (see PendingList).
describe("invitation regions stay named", () => {
  it("the owner's pending list is a region named like its heading", async () => {
    renderOwnerPage("owner");
    const region = await screen.findByRole("region", { name: "الدعوات المعلقة" });
    expect(within(region).getByRole("heading", { level: 2, name: "الدعوات المعلقة" })).toBeInTheDocument();
    expect(within(region).getByRole("list", { name: "الدعوات المعلقة" })).toBeInTheDocument();
  });

  it("the invitee's list is a region named like its heading", async () => {
    renderMine();
    const region = await screen.findByRole("region", { name: "الدعوات" });
    expect(within(region).getByRole("heading", { level: 2, name: "الدعوات" })).toBeInTheDocument();
  });

  it("the welcome screen's compact list is named 'دعوات بانتظارك'", async () => {
    const c = client();
    vi.spyOn(api.myInvitations, "list").mockResolvedValue([mine]);
    render(
      <QueryClientProvider client={c}>
        <MemoryRouter>
          <MyInvitationsList compact />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const region = await screen.findByRole("region", { name: "دعوات بانتظارك" });
    expect(within(region).getByRole("heading", { level: 2, name: "دعوات بانتظارك" })).toBeInTheDocument();
  });
});
