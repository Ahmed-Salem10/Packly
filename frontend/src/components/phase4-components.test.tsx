import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { navFor, staffNav } from "../app/nav";
import { actionLabel } from "../features/factory/labels";
import { precheck } from "../features/files/upload";
import { notificationText } from "../features/notifications/labels";
import { expectNoSeriousAxeViolations } from "../test/axe";
import { Checklist } from "./Checklist";
import { ChipSelect } from "./ChipSelect";
import { FileDropzone } from "./FileDropzone";
import { StatusTimeline } from "./StatusTimeline";

const ORG = "0190f2b4-0000-7000-8000-000000000001";

function Chips({ initial }: { initial: string[] }) {
  const [value, setValue] = useState(initial);
  return (
    <ChipSelect
      legend="الخامات"
      max={2}
      value={value}
      onChange={setValue}
      options={[
        { code: "kraft", label: "كرافت", active: true },
        { code: "duplex", label: "دوبلكس", active: true },
        { code: "old", label: "قديمة", active: false },
        { code: "pet", label: "PET", active: true },
      ]}
    />
  );
}

describe("ChipSelect", () => {
  it("toggles values, respects the maximum and keeps an inactive value removable", async () => {
    const user = userEvent.setup();
    const { container } = render(<Chips initial={["old"]} />);
    const old = screen.getByRole("checkbox", { name: /قديمة/ });
    expect(old).toBeChecked();
    expect(old).toBeEnabled(); // selected: can be removed
    await user.click(screen.getByRole("checkbox", { name: "كرافت" }));
    expect(screen.getByRole("checkbox", { name: "كرافت" })).toBeChecked();
    // Two selected (old + kraft): the maximum, so the others are blocked.
    expect(screen.getByRole("checkbox", { name: "PET" })).toBeDisabled();
    await user.click(old);
    expect(old).not.toBeChecked();
    // Inactive and unselected: cannot be newly chosen.
    expect(screen.getByRole("checkbox", { name: /قديمة/ })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "PET" })).toBeEnabled();
    await expectNoSeriousAxeViolations(container);
  });
});

describe("FileDropzone", () => {
  it("sends accepted files and reports refused ones without sending them", async () => {
    const onFiles = vi.fn();
    const onRejected = vi.fn();
    const { container } = render(
      <FileDropzone label="ارفع مستنداً" hint="PDF أو صورة" types={["application/pdf", "image/png"]} multiple onFiles={onFiles} onRejected={onRejected} />,
    );
    const input = screen.getByLabelText(/ارفع مستنداً/);
    const good = new File(["%PDF-1.4"], "cr.pdf", { type: "application/pdf" });
    const bad = new File(["x"], "run.exe");
    fireEvent.change(input, { target: { files: [good, bad] } });
    expect(onFiles).toHaveBeenCalledWith([good]);
    expect(onRejected).toHaveBeenCalledWith(expect.stringContaining("run.exe"));
    await expectNoSeriousAxeViolations(container);
  });

  it("checks size and type before upload", () => {
    expect(precheck(new File([], "a.pdf"), ["application/pdf"])).toBe("الملف فارغ.");
    expect(precheck(new File(["x"], "a.pdf"), ["image/png"])).toMatch(/PNG/);
    expect(precheck(new File(["x"], "a.PNG"), ["image/png"])).toBeNull();
  });
});

describe("Checklist and StatusTimeline", () => {
  it("counts required items and links the missing ones", async () => {
    const { container } = render(
      <MemoryRouter>
        <Checklist
          label="اكتمال الملف"
          items={[
            { key: "a", label: "البيانات الأساسية", done: true, required: true },
            { key: "b", label: "منتج", done: false, required: true, to: "/x" },
            { key: "c", label: "صورة", done: false, required: false },
          ]}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("اكتمل 1 من 2 من العناصر المطلوبة")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "أكمله الآن" })).toHaveAttribute("href", "/x");
    await expectNoSeriousAxeViolations(container);
  });

  it("renders events as an ordered list, text only", async () => {
    const { container } = render(
      <StatusTimeline
        label="السجل"
        events={[
          { key: "1", title: "مراجعة", status: { text: "مرفوض", tone: "error" }, at: "2026-12-01T10:00:00Z", details: "<b>x</b>" },
        ]}
      />,
    );
    expect(screen.getByRole("list", { name: "السجل" })).toBeInTheDocument();
    expect(screen.getByText("<b>x</b>")).toBeInTheDocument(); // not parsed as HTML
    await expectNoSeriousAxeViolations(container);
  });
});

describe("Phase 4 navigation and labels", () => {
  // Phase 5 changed the buyer menu on purpose: it adds the buyer's RFQs.
  it("gives factory organizations the factory menu; Phase 5 adds RFQs (buyers) and incoming RFQs (factories)", () => {
    expect(navFor(ORG, "owner", "factory").map((i) => i.to)).toEqual([
      `/o/${ORG}`,
      // Phase 5, Step 5.2: the factory's incoming RFQs, right after the dashboard.
      `/o/${ORG}/rfq-invitations`,
      // Step 5.3: orders, after the incoming RFQs.
      `/o/${ORG}/orders`,
      `/o/${ORG}/factory/profile`,
      `/o/${ORG}/factory/products`,
      `/o/${ORG}/factory/gallery`,
      `/o/${ORG}/factory/verification`,
      `/o/${ORG}/members`,
      `/o/${ORG}/invitations`,
      `/o/${ORG}/settings`,
    ]);
    expect(navFor(ORG, "member", "buyer").map((i) => i.to)).toEqual([
      `/o/${ORG}`,
      `/o/${ORG}/rfqs`,
      `/o/${ORG}/quotes`,
      `/o/${ORG}/factories`,
      // Step 5.3: orders, after the RFQs.
      `/o/${ORG}/orders`,
      `/o/${ORG}/tools`,
      // The brand starter: a full-screen page of its own.
      "/start",
      `/o/${ORG}/members`,
      `/o/${ORG}/settings`,
    ]);
    expect(staffNav("s", 3).find((i) => i.to === "/admin/verification")?.count).toBe(3);
  });

  it("labels overview actions with the screen that resolves them", () => {
    expect(actionLabel("complete_capability")).toEqual({ text: "أكمل: منتج أو خدمة واحدة على الأقل", screen: "products" });
    expect(actionLabel("add_gallery").screen).toBe("gallery");
    expect(actionLabel("replace_inactive_values").screen).toBe("products");
  });

  it("links verification notifications to the factory's verification page", () => {
    const n = {
      id: "n",
      kind: "verification.changes_requested",
      created_at: "2026-12-01T10:00:00Z",
      read_at: null,
      organization: { id: ORG, name: "Nile" },
    };
    expect(notificationText(n).to).toBe(`/o/${ORG}/factory/verification`);
    expect(notificationText({ ...n, kind: "verification.submitted", organization: null }).to).toBe("/admin/verification");
  });
});
