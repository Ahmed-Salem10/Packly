import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { addDays, addMonths, monthWeeks, parseDate, parseTime } from "../lib/dates";
import { expectNoSeriousAxeViolations } from "../test/axe";
import { DateField, TimeField } from "./DateField";
import { FileDownload } from "./FileCard";

describe("dates", () => {
  it("reads both orders and Arabic digits, and refuses days that do not exist", () => {
    expect(parseDate("2026-12-30")).toBe("2026-12-30");
    expect(parseDate("٣٠/١٢/٢٠٢٦")).toBe("2026-12-30");
    expect(parseDate("5/1/2027")).toBe("2027-01-05");
    for (const bad of ["", "2026-12", "31/2/2027", "2026-13-01"]) expect(parseDate(bad)).toBeNull();
    expect(parseTime("9:30")).toBe("09:30");
    for (const bad of ["24:00", "9", "10:60"]) expect(parseTime(bad)).toBeNull();
  });

  it("moves over month ends and starts weeks on Saturday", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addMonths("2027-01-31", 1)).toBe("2027-02-28");
    expect(addMonths("2027-01-15", -1)).toBe("2026-12-15");
    const weeks = monthWeeks("2026-12-24");
    expect(weeks[0]?.[0]).toBe("2026-11-28"); // a Saturday
    expect(weeks.flat()).toContain("2026-12-31");
  });
});

function Host({ onValue, min }: { onValue: (v: string) => void; min?: string }) {
  const [value, setValue] = useState("2027-01-10");
  return (
    <DateField
      label="التاريخ"
      value={value}
      {...(min ? { min } : {})}
      onChange={(v) => {
        setValue(v);
        onValue(v);
      }}
    />
  );
}

describe("date and time fields", () => {
  it("picks a day with the keyboard and gives the focus back", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    const { container } = render(<Host onValue={onValue} />);
    const open = screen.getByRole("button", { name: "فتح التقويم" });
    await user.click(open);
    await expectNoSeriousAxeViolations(container);
    // The next day is to the left.
    await user.keyboard("{ArrowLeft}{ArrowDown}{Enter}");
    expect(onValue).toHaveBeenLastCalledWith("2027-01-18");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(open).toHaveFocus();
    await user.click(open);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does not pick a day before the first allowed one", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    render(<Host onValue={onValue} min="2027-01-10" />);
    await user.click(screen.getByRole("button", { name: "فتح التقويم" }));
    await user.keyboard("{ArrowRight}{Enter}");
    expect(onValue).not.toHaveBeenCalled();
  });

  it("replaces the whole date when typing over it", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    render(<Host onValue={onValue} />);
    const input = screen.getByLabelText<HTMLInputElement>("التاريخ");
    act(() => {
      input.focus();
    });
    expect(input).toHaveValue("2027-01-10");
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 10]);
    await user.keyboard("2027-02-05");
    expect(onValue).toHaveBeenLastCalledWith("2027-02-05");
  });

  it("shows what will be sent once half-typed text loses the focus", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    render(<Host onValue={onValue} />);
    const input = screen.getByLabelText("التاريخ");
    await user.clear(input);
    await user.type(input, "2027-0");
    expect(onValue).toHaveBeenLastCalledWith("");
    await user.tab();
    fireEvent.blur(input);
    expect(input).toHaveValue("");
  });

  it("picks a time", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<TimeField label="الوقت" value="" onChange={onChange} />);
    await user.click(screen.getByRole("button", { name: "اختيار الساعة" }));
    await user.click(screen.getByRole("button", { name: "14:30" }));
    expect(onChange).toHaveBeenCalledWith("14:30");
  });
});

it("a file card names the file, its kind and its size", async () => {
  const onDownload = vi.fn();
  render(<FileDownload filename="spec.pdf" size={2_097_152} note="البند 1" onDownload={onDownload} />);
  const button = screen.getByRole("button", { name: "تنزيل spec.pdf (البند 1)" });
  expect(button).toHaveTextContent("PDF · 2.0 ميجابايت · البند 1");
  await userEvent.click(button);
  expect(onDownload).toHaveBeenCalled();
});
