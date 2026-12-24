import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Me, Member, MemberPage, OrganizationDetail, Role } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { membersKey } from "../../features/members/queries";
import { orgKey } from "../../features/organizations/queries";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { MembersPage } from "./MembersPage";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const ME = "0190f2b4-0000-7000-8000-0000000000aa";
const SARA = "0190f2b4-0000-7000-8000-0000000000bb";
const OMAR = "0190f2b4-0000-7000-8000-0000000000cc";
const LAYLA = "0190f2b4-0000-7000-8000-0000000000dd";

function member(id: string, name: string, role: Role): Member {
  return {
    user: { id, name, email: `${name.toLowerCase()}@example.com` },
    role,
    joined_at: "2026-12-05T10:00:00Z",
  };
}

const people = {
  me: (role: Role) => member(ME, "Ahmed", role),
  sara: member(SARA, "Sara", "member"),
  omar: member(OMAR, "Omar", "owner"),
  layla: member(LAYLA, "Layla", "viewer"),
};

function detail(role: Role, count = 4): OrganizationDetail {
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
    member_count: count,
  };
}

const me: Me = {
  user: { id: ME, name: "Ahmed", email: "ahmed@example.com", phone: null },
  memberships: [],
  staff: null,
};

function page(items: Member[], next: string | null = null): MemberPage {
  return { items, next_cursor: next };
}

function setup(role: Role, items: Member[], next: string | null = null, failWith?: ApiError) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  client.setQueryData(ME_KEY, me);
  const list = vi.spyOn(api.members, "list");
  if (failWith) list.mockRejectedValue(failWith);
  else list.mockResolvedValue(page(items, next));
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const remove = vi.spyOn(client, "removeQueries");
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/o/${ORG}/members`]}>
        <Routes>
          <Route path="/" element={<h1>HOME</h1>} />
          <Route path="/o/:orgId" element={<Outlet context={detail(role, items.length)} />}>
            <Route path="members" element={<MembersPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { client, list, invalidate, remove, user: userEvent.setup() };
}

const table = () => screen.getByRole("table", { name: "أعضاء المنشأة" });
const cards = () => screen.getByRole("list", { name: "أعضاء المنشأة" });

beforeEach(() => {
  localStorage.clear();
});

describe("members page: rendering", () => {
  it("lists members in a table and in cards, with (أنت) on the caller", async () => {
    setup("owner", [people.me("owner"), people.sara, people.layla]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    expect(table().className).toContain("hidden");
    expect(table().className).toContain("md:table");
    expect(cards().className).toContain("md:hidden");
    const rows = within(table()).getAllByRole("row");
    expect(rows).toHaveLength(4); // header + 3
    expect(within(table()).getByText("(أنت)")).toBeInTheDocument();
    const email = within(table()).getByText("sara@example.com");
    expect(email.tagName).toBe("BDI");
    expect(email).toHaveAttribute("dir", "ltr");
    expect(within(table()).getAllByText("2026/12/05").length).toBeGreaterThan(0);
  });

  it("shows owners the row actions, leave and transfer", async () => {
    const { user } = setup("owner", [people.me("owner"), people.sara]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    expect(screen.getByRole("button", { name: "مغادرة المنشأة" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "نقل الملكية" })).toBeInTheDocument();
    await user.click(within(table()).getByRole("button", { name: "إجراءات Sara" }));
    expect(screen.getByRole("menuitem", { name: "تغيير الدور" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "نقل الملكية إليه" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "إزالة من المنشأة" })).toBeInTheDocument();
  });

  it("offers only 'change my role' on the owner's own row", async () => {
    const { user } = setup("owner", [people.me("owner"), people.omar]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(within(table()).getByRole("button", { name: "إجراءات Ahmed" }));
    expect(screen.getAllByRole("menuitem").map((i) => i.textContent)).toEqual(["تغيير دوري"]);
  });

  it.each<Role>(["member", "viewer"])("gives a %s no management controls", async (role) => {
    setup(role, [people.me(role), people.sara, people.omar]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    expect(screen.queryByRole("button", { name: /^إجراءات/ })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "الإجراءات" })).toBeNull();
    expect(screen.queryByRole("button", { name: "نقل الملكية" })).toBeNull();
    expect(screen.getByRole("button", { name: "مغادرة المنشأة" })).toBeInTheDocument();
  });

  it("loads more pages with عرض المزيد", async () => {
    const { list, user } = setup("viewer", [people.me("viewer"), people.sara], "cursor-1");
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    list.mockResolvedValueOnce(page([people.layla]));
    await user.click(screen.getByRole("button", { name: "عرض المزيد" }));
    await within(table()).findByText("Layla");
    expect(list).toHaveBeenLastCalledWith(ORG, "cursor-1", 50);
    expect(screen.queryByRole("button", { name: "عرض المزيد" })).toBeNull();
  });

  it("shows a retryable error", async () => {
    const { list, user } = setup("viewer", [], null, new ApiError(503, "service_unavailable", null, null));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "الخدمة غير متاحة مؤقتاً. حاول مرة أخرى بعد قليل.",
    );
    list.mockResolvedValue(page([people.me("viewer")]));
    await user.click(screen.getByRole("button", { name: "إعادة المحاولة" }));
    expect(await screen.findByRole("table", { name: "أعضاء المنشأة" })).toBeInTheDocument();
  });

  it("has no serious or critical axe violations", async () => {
    setup("owner", [people.me("owner"), people.sara, people.omar]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await expectNoSeriousAxeViolations(document.body);
  });
});

describe("members page: role change and removal", () => {
  it("changes a role and refreshes the organization", async () => {
    const { user, invalidate } = setup("owner", [people.me("owner"), people.sara]);
    const change = vi.spyOn(api.members, "changeRole").mockResolvedValue({ ...people.sara, role: "viewer" });
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(within(table()).getByRole("button", { name: "إجراءات Sara" }));
    await user.click(screen.getByRole("menuitem", { name: "تغيير الدور" }));
    const dialog = screen.getByRole("dialog", { name: "تغيير دور Sara" });
    const save = within(dialog).getByRole("button", { name: "حفظ الدور" });
    expect(within(dialog).getByRole("radio", { name: /^عضو/ })).toBeChecked();
    expect(save).toBeDisabled();
    await user.click(within(dialog).getByRole("radio", { name: /^مشاهدة فقط/ }));
    await user.click(save);
    expect(change).toHaveBeenCalledWith(ORG, SARA, "viewer");
    expect(await screen.findByRole("status")).toHaveTextContent("تم تغيير دور Sara إلى مشاهدة فقط.");
    expect(invalidate).toHaveBeenCalledWith({ queryKey: orgKey(ORG) });
  });

  it("on 403 refetches the role and the organization and explains in the dialog", async () => {
    const { user, invalidate } = setup("owner", [people.me("owner"), people.sara]);
    vi.spyOn(api.members, "remove").mockRejectedValue(new ApiError(403, "forbidden", null, null));
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(within(table()).getByRole("button", { name: "إجراءات Sara" }));
    await user.click(screen.getByRole("menuitem", { name: "إزالة من المنشأة" }));
    const dialog = screen.getByRole("dialog", { name: "إزالة Sara من المنشأة؟" });
    await user.click(within(dialog).getByRole("button", { name: "إزالة" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "صلاحيتك في هذه المنشأة لا تسمح بهذا الإجراء.",
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ME_KEY });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: orgKey(ORG) });
  });

  it("on member_not_found refreshes only the member list", async () => {
    const { user, invalidate } = setup("owner", [people.me("owner"), people.sara]);
    vi.spyOn(api.members, "remove").mockRejectedValue(new ApiError(404, "member_not_found", null, null));
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(within(table()).getByRole("button", { name: "إجراءات Sara" }));
    await user.click(screen.getByRole("menuitem", { name: "إزالة من المنشأة" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "إزالة" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("لم يعد هذا الشخص عضواً في المنشأة.");
    expect(invalidate).toHaveBeenCalledWith({ queryKey: membersKey(ORG) });
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ME_KEY });
  });
});

describe("members page: leaving", () => {
  it("explains and blocks the sole owner", async () => {
    const { user } = setup("owner", [people.me("owner"), people.sara]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(screen.getByRole("button", { name: "مغادرة المنشأة" }));
    const dialog = screen.getByRole("dialog", { name: "مغادرة المنشأة؟" });
    expect(dialog).toHaveTextContent("أنت المالك الوحيد. انقل الملكية أو عيّن مالكاً آخر أولاً.");
    expect(within(dialog).getByRole("button", { name: "مغادرة" })).toBeDisabled();
  });

  it("a member leaves: the organization is forgotten and the app goes home", async () => {
    localStorage.setItem("packly.lastOrg", ORG);
    const { user, invalidate, remove } = setup("member", [people.me("member"), people.omar]);
    const leave = vi.spyOn(api.members, "remove").mockResolvedValue(undefined);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(screen.getByRole("button", { name: "مغادرة المنشأة" }));
    const dialog = screen.getByRole("dialog", { name: "مغادرة المنشأة؟" });
    await user.click(within(dialog).getByRole("button", { name: "مغادرة" }));
    expect(await screen.findByRole("heading", { name: "HOME" })).toBeInTheDocument();
    expect(leave).toHaveBeenCalledWith(ORG, ME);
    expect(remove).toHaveBeenCalledWith({ queryKey: orgKey(ORG) });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ME_KEY });
    // `/` chooses from /v1/me, so it is refetched before the page moves on.
    const meCall = invalidate.mock.calls.findIndex(([f]) => f?.queryKey === ME_KEY);
    const meOrder = invalidate.mock.invocationCallOrder[meCall] ?? Infinity;
    expect(meOrder).toBeLessThan(remove.mock.invocationCallOrder[0] ?? -1);
    expect(localStorage.getItem("packly.lastOrg")).toBeNull();
  });
});

describe("members page: ownership transfer (design 8.4, 12.4)", () => {
  async function openTransfer(items: Member[]) {
    const ctx = setup("owner", items);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await ctx.user.click(screen.getByRole("button", { name: "نقل الملكية" }));
    return { ...ctx, dialog: screen.getByRole("dialog", { name: "نقل الملكية" }) };
  }
  const choices = (dialog: HTMLElement) => ({
    keep: within(dialog).getByRole("radio", { name: /^أبقى مالكاً/ }),
    member: within(dialog).getByRole("radio", { name: /^عضو/ }),
    viewer: within(dialog).getByRole("radio", { name: /^مشاهدة فقط/ }),
  });

  it("lists every member except the caller, co-owners included, with nothing chosen", async () => {
    const { dialog } = await openTransfer([people.me("owner"), people.sara, people.omar, people.layla]);
    const select = within(dialog).getByRole("combobox", { name: "العضو الذي ستنقل إليه الملكية" });
    const options = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["اختر عضواً", "Sara (عضو)", "Omar (مالك)", "Layla (مشاهدة فقط)"]);
    const { keep, member: asMember, viewer } = choices(dialog);
    expect([keep, asMember, viewer].some((r) => (r as HTMLInputElement).checked)).toBe(false);
    expect(within(dialog).getByRole("button", { name: "تأكيد النقل" })).toBeDisabled();
  });

  it("needs both choices before confirming", async () => {
    const { dialog, user } = await openTransfer([people.me("owner"), people.sara]);
    const confirm = within(dialog).getByRole("button", { name: "تأكيد النقل" });
    await user.selectOptions(within(dialog).getByRole("combobox"), SARA);
    expect(confirm).toBeDisabled();
    await user.click(choices(dialog).member);
    expect(confirm).toBeEnabled();
  });

  it("for a co-owner disables only keep_owner, and re-enables it for a non-owner", async () => {
    const { dialog, user } = await openTransfer([people.me("owner"), people.sara, people.omar]);
    await user.selectOptions(within(dialog).getByRole("combobox"), OMAR);
    const { keep, member: asMember, viewer } = choices(dialog);
    expect(keep).toBeDisabled();
    expect(asMember).toBeEnabled();
    expect(viewer).toBeEnabled();
    expect(dialog).toHaveTextContent("هذا العضو مالك بالفعل. اختر دورك الجديد إن أردت التنحي");
    await user.selectOptions(within(dialog).getByRole("combobox"), SARA);
    expect(choices(dialog).keep).toBeEnabled();
    expect(dialog).not.toHaveTextContent("هذا العضو مالك بالفعل");
  });

  it("clears keep_owner when the target becomes a co-owner", async () => {
    const { dialog, user } = await openTransfer([people.me("owner"), people.sara, people.omar]);
    await user.selectOptions(within(dialog).getByRole("combobox"), SARA);
    await user.click(choices(dialog).keep);
    await user.selectOptions(within(dialog).getByRole("combobox"), OMAR);
    expect(choices(dialog).keep).not.toBeChecked();
    expect(within(dialog).getByRole("button", { name: "تأكيد النقل" })).toBeDisabled();
  });

  it.each([
    [SARA, "keep", "سيصبح Sara مالكاً، وستبقى مالكاً."],
    [SARA, "member", "سيصبح Sara مالكاً، وسيصبح دورك: عضو."],
    [SARA, "viewer", "سيصبح Sara مالكاً، وسيصبح دورك: مشاهدة فقط."],
    [OMAR, "member", "سيبقى Omar مالكاً، وسيصبح دورك: عضو."],
    [OMAR, "viewer", "سيبقى Omar مالكاً، وسيصبح دورك: مشاهدة فقط."],
  ] as const)("summary for %s / %s", async (target, choice, text) => {
    const { dialog, user } = await openTransfer([people.me("owner"), people.sara, people.omar]);
    await user.selectOptions(within(dialog).getByRole("combobox"), target);
    await user.click(choices(dialog)[choice]);
    expect(within(dialog).getByRole("status")).toHaveTextContent(text);
  });

  it("transfers, then refreshes the organization and /v1/me", async () => {
    const { dialog, user, invalidate } = await openTransfer([people.me("owner"), people.omar]);
    const transfer = vi.spyOn(api.members, "transfer").mockResolvedValue({
      target: people.omar,
      previous_owner: people.me("member"),
    });
    await user.selectOptions(within(dialog).getByRole("combobox"), OMAR);
    await user.click(choices(dialog).member);
    await user.click(within(dialog).getByRole("button", { name: "تأكيد النقل" }));
    expect(transfer).toHaveBeenCalledWith(ORG, { target_user_id: OMAR, previous_owner: "member" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: orgKey(ORG) });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ME_KEY });
    expect(screen.getByRole("status")).toHaveTextContent("تم نقل الملكية.");
  });

  it("opens with the row's member chosen from the row action", async () => {
    const { user } = setup("owner", [people.me("owner"), people.sara]);
    await screen.findByRole("table", { name: "أعضاء المنشأة" });
    await user.click(within(table()).getByRole("button", { name: "إجراءات Sara" }));
    await user.click(screen.getByRole("menuitem", { name: "نقل الملكية إليه" }));
    const dialog = screen.getByRole("dialog", { name: "نقل الملكية" });
    expect(within(dialog).getByRole("combobox")).toHaveValue(SARA);
  });

  it("shows already_owner from the server in the dialog", async () => {
    const { dialog, user } = await openTransfer([people.me("owner"), people.sara]);
    vi.spyOn(api.members, "transfer").mockRejectedValue(new ApiError(409, "already_owner", null, null));
    await user.selectOptions(within(dialog).getByRole("combobox"), SARA);
    await user.click(choices(dialog).keep);
    await user.click(within(dialog).getByRole("button", { name: "تأكيد النقل" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("هذا العضو مالك بالفعل.");
  });
});
