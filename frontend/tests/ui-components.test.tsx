import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Dialog } from "@/shared/components/ui/Dialog";
import { SegmentedControl } from "@/shared/components/ui/SegmentedControl";

function DialogHarness(): React.JSX.Element {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open details
      </button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Details">
        <p>Dialog body</p>
      </Dialog>
    </>
  );
}

function open(): { opener: HTMLElement; dialog: HTMLElement } {
  render(<DialogHarness />);
  const opener = screen.getByRole("button", { name: "Open details" });
  opener.focus();
  fireEvent.click(opener);
  return { opener, dialog: screen.getByRole("dialog", { name: "Details" }) };
}

describe("Dialog", () => {
  it.each([
    ["Escape", (dialog: HTMLElement) => fireEvent(dialog, new Event("cancel"))],
    [
      "a click outside",
      (dialog: HTMLElement) => {
        fireEvent.pointerDown(dialog);
        fireEvent.pointerUp(dialog);
        fireEvent.click(dialog);
      },
    ],
    ["the close button", () => fireEvent.click(screen.getByLabelText("Close"))],
  ])("closes on %s and returns focus", (_name, close) => {
    const { opener, dialog } = open();
    expect(document.body.style.overflow).toBe("hidden");

    close(dialog);

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("");
    expect(opener).toHaveFocus();
  });

  // A drag between the content and the backdrop sends the click to the dialog.
  it.each([
    ["starts inside and ends outside", "inside", "outside"],
    ["starts outside and ends inside", "outside", "inside"],
  ])("stays open when a drag %s", (_name, from, to) => {
    const { dialog } = open();
    const at = (place: string): HTMLElement =>
      place === "inside" ? screen.getByText("Dialog body") : dialog;

    fireEvent.pointerDown(at(from));
    fireEvent.pointerUp(at(to));
    fireEvent.click(dialog);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("stays open on a click inside", () => {
    open();
    fireEvent.click(screen.getByText("Dialog body"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

function RangeHarness(): React.JSX.Element {
  const [value, setValue] = useState<"4" | "8">("4");
  return (
    <SegmentedControl
      label="Range"
      options={[
        { value: "4", label: "4 weeks" },
        { value: "8", label: "8 weeks" },
      ]}
      value={value}
      onChange={setValue}
    />
  );
}

describe("SegmentedControl", () => {
  it("uses real buttons and marks the chosen one as pressed", () => {
    render(<RangeHarness />);
    expect(screen.getByRole("group", { name: "Range" })).toBeInTheDocument();
    const four = screen.getByRole("button", { name: "4 weeks" });
    const eight = screen.getByRole("button", { name: "8 weeks" });
    expect(four).toHaveAttribute("aria-pressed", "true");

    // A native button: reachable by Tab, activated by Enter and Space.
    expect(eight).toHaveProperty("type", "button");
    eight.focus();
    fireEvent.click(eight);

    expect(eight).toHaveAttribute("aria-pressed", "true");
    expect(four).toHaveAttribute("aria-pressed", "false");
    expect(eight).toHaveFocus();
  });
});
