import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import { navFor } from "../../app/nav";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { messageFor } from "../../lib/messages";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { orgKey } from "../organizations/queries";
import { membersKey } from "./queries";
import { RoleBadge } from "./RoleBadge";

const ORG = "0190f2b4-0000-7000-8000-000000000001";

describe("member data layer", () => {
  it("keeps the member list under the organization key", () => {
    expect(membersKey(ORG)).toEqual(["organization", ORG, "members"]);
    expect(membersKey(ORG).slice(0, 2)).toEqual([...orgKey(ORG)]);
  });

  it("adds Members to the organization navigation", () => {
    const items = navFor(ORG);
    expect(items.map((i) => [i.to, i.label])).toEqual([
      [`/o/${ORG}`, "الرئيسية"],
      [`/o/${ORG}/members`, "الأعضاء"],
      [`/o/${ORG}/settings`, "ملف المنشأة"],
    ]);
    expect(navFor(null).map((i) => i.to)).toEqual(["/welcome"]);
  });

  it.each([
    ["last_owner", 409, "يجب أن يبقى للمنشأة مالك واحد على الأقل. عيّن مالكاً آخر أولاً."],
    ["already_owner", 409, "هذا العضو مالك بالفعل."],
    ["member_not_found", 404, "لم يعد هذا الشخص عضواً في المنشأة."],
    ["self_transfer", 409, "لا يمكنك نقل الملكية إلى نفسك."],
  ])("maps %s to its Arabic message", (code, status, text) => {
    expect(messageFor(new ApiError(status, code, "r", null))).toBe(text);
  });

  it("uses the existing wait-time message for the flood limit", () => {
    expect(messageFor(new ApiError(429, "rate_limited", "r", 30))).toBe(
      "محاولات كثيرة في وقت قصير. حاول مرة أخرى بعد 30 ثانية.",
    );
  });
});

describe("RoleBadge", () => {
  it.each([
    ["owner", "مالك"],
    ["member", "عضو"],
    ["viewer", "مشاهدة فقط"],
  ] as const)("labels %s in Arabic", (role, label) => {
    render(<RoleBadge role={role} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

function Harness({
  pending = false,
  error = null,
  onConfirm = () => undefined,
  tone = "danger",
}: {
  pending?: boolean;
  error?: string | null;
  onConfirm?: () => void;
  tone?: "danger" | "primary";
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => { setOpen(true); }}>
        افتح
      </button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="إزالة سارة من المنشأة؟"
        description="ستفقد سارة الوصول إلى المنشأة فوراً."
        confirmLabel="إزالة"
        tone={tone}
        pending={pending}
        error={error}
        onConfirm={onConfirm}
      />
    </>
  );
}

describe("ConfirmDialog", () => {
  it("is labelled, starts on cancel for destructive actions, and returns focus", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "افتح" });
    await user.click(trigger);
    const dialog = screen.getByRole("dialog", { name: "إزالة سارة من المنشأة؟" });
    expect(dialog).toHaveAccessibleDescription("ستفقد سارة الوصول إلى المنشأة فوراً.");
    expect(screen.getByRole("button", { name: "إلغاء" })).toHaveFocus();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(trigger).toHaveFocus();
  });

  it("starts on confirm for non-destructive actions", async () => {
    const user = userEvent.setup();
    render(<Harness tone="primary" />);
    await user.click(screen.getByRole("button", { name: "افتح" }));
    expect(screen.getByRole("button", { name: "إزالة" })).toHaveFocus();
  });

  it("calls onConfirm", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(<Harness onConfirm={onConfirm} />);
    await user.click(screen.getByRole("button", { name: "افتح" }));
    await user.click(screen.getByRole("button", { name: "إزالة" }));
    expect(onConfirm).toHaveBeenCalledOnce();
  });

  it("cannot be dismissed while pending, and both buttons are disabled", async () => {
    const user = userEvent.setup();
    render(<Harness pending />);
    await user.click(screen.getByRole("button", { name: "افتح" }));
    const confirm = screen.getByRole("button", { name: "إزالة" });
    expect(confirm).toBeDisabled();
    expect(confirm).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "إلغاء" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("shows errors inside the dialog as an alert", async () => {
    const user = userEvent.setup();
    render(<Harness error="لم يعد هذا الشخص عضواً في المنشأة." />);
    await user.click(screen.getByRole("button", { name: "افتح" }));
    expect(screen.getByRole("dialog")).toContainElement(
      screen.getByRole("alert"),
    );
    expect(screen.getByRole("alert")).toHaveTextContent("لم يعد هذا الشخص عضواً في المنشأة.");
  });

  it("has no serious or critical axe violations", async () => {
    const user = userEvent.setup();
    render(<Harness error="خطأ" />);
    await user.click(screen.getByRole("button", { name: "افتح" }));
    await expectNoSeriousAxeViolations(document.body);
  });
});
