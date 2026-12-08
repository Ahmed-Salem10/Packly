import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Operation } from "../../api/http";
import { OperationStatusView, failureText } from "./OperationStatus";
import { isTerminal, pollDelay } from "./useOperation";

const base: Operation = {
  id: "op1",
  kind: "test.operation",
  status: "running",
  cancel_requested: false,
  cancellable: true,
  progress: { done: 2, total: 4, stage: "parse" },
  result: null,
  error_code: null,
  created_at: "2026-12-08T10:00:00Z",
  updated_at: "2026-12-08T10:00:05Z",
};

describe("polling", () => {
  it("backs off from 1 s to a 10 s ceiling", () => {
    expect([0, 1, 2, 3, 4].map(pollDelay)).toEqual([1000, 1000, 1500, 2250, 3375]);
    expect(pollDelay(20)).toBe(10_000);
  });

  it("stops at terminal states only", () => {
    expect(["queued", "running"].map((s) => isTerminal(s as Operation["status"]))).toEqual([false, false]);
    expect(["succeeded", "failed", "cancelled"].every((s) => isTerminal(s as Operation["status"]))).toBe(true);
  });
});

describe("failureText", () => {
  it("never shows a raw code", () => {
    expect(failureText("unhandled:KeyError")).not.toContain("KeyError");
    expect(failureText("provider_503")).not.toContain("503");
    expect(failureText(null)).toBe("تعذّر إكمال العملية. حاول مرة أخرى لاحقاً.");
    expect(failureText("quota_exceeded")).toContain("الحد المسموح");
  });
});

describe("OperationStatusView", () => {
  it("shows progress and a cancel action when the server allows it", async () => {
    const onCancel = vi.fn();
    render(<OperationStatusView operation={base} onCancel={onCancel} />);
    const bar = screen.getByRole("progressbar", { name: "تقدّم العملية" });
    expect(bar).toHaveAttribute("aria-valuenow", "2");
    expect(bar).toHaveAttribute("aria-valuemax", "4");
    await userEvent.click(screen.getByRole("button", { name: "إلغاء العملية" }));
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("hides cancel when not cancellable and explains a failure", () => {
    render(
      <OperationStatusView
        operation={{ ...base, status: "failed", cancellable: false, error_code: "timeout", progress: null }}
        onCancel={() => undefined}
      />,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("استغرقت العملية وقتاً أطول من المسموح.");
  });
});
