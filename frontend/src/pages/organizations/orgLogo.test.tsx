import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { api } from "../../api/http";
import { OrgSettingsPage } from "./OrgSettingsPage";

const detail = vi.hoisted(() => ({
  role: "owner",
  member_count: 1,
  organization: {
    id: "org-1",
    name: "مصنع الدلتا",
    type: "factory",
    verified: false,
    address: null,
    created_at: "2026-12-20T10:00:00Z",
    logo_file_id: "old",
  },
}));
vi.mock("./OrgLayout", () => ({ useOrgDetail: () => detail }));

function open() {
  vi.spyOn(api.files, "content").mockReturnValue(new Promise(() => undefined));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <OrgSettingsPage />
    </QueryClientProvider>,
  );
  return userEvent.setup({ applyAccept: false });
}

it("an owner replaces and removes the logo; other files are refused before upload", async () => {
  const upload = vi
    .spyOn(api.files, "upload")
    .mockResolvedValue({ id: "new" } as Awaited<ReturnType<typeof api.files.upload>>);
  const setLogo = vi
    .spyOn(api.organizations, "setLogo")
    .mockImplementation((_org, id) => Promise.resolve({ logo_file_id: id }));
  const user = open();
  const input = screen.getByLabelText("لوجو المنشأة");
  await user.upload(input, new File(["x"], "logo.pdf", { type: "application/pdf" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("نوع الملف غير مسموح");
  expect(upload).not.toHaveBeenCalled();
  await user.upload(input, new File(["x"], "logo.png", { type: "image/png" }));
  expect(await screen.findByText("تم حفظ اللوجو.")).toBeInTheDocument();
  expect(setLogo).toHaveBeenLastCalledWith("org-1", "new");
  await user.click(screen.getByRole("button", { name: "إزالة اللوجو" }));
  expect(await screen.findByText("أُزيل اللوجو.")).toBeInTheDocument();
  expect(setLogo).toHaveBeenLastCalledWith("org-1", null);
});

it("a member cannot change it", () => {
  detail.role = "member";
  open();
  expect(screen.queryByLabelText("لوجو المنشأة")).toBeNull();
});
