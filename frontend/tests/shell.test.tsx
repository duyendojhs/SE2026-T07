import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import { navigation } from "@/shared/config/navigation";
import { setDesktop } from "./setup";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
describe("foundation shell", () => {
  it("renders landmarks, content and the valid active destination", () => {
    render(
      <AppShell>
        <h1>Page content</h1>
      </AppShell>,
    );
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("banner")).toBeVisible();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Page content",
    );
    expect(
      screen.getByRole("link", { name: "Skip to content" }),
    ).toHaveAttribute("href", "#main-content");
    expect(navigation.map((item) => item.href)).toEqual(["/"]);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });
  it("opens, closes and restores focus after cancel and navigation", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    await user.click(trigger);
    const dialog = screen.getByRole("dialog");
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(document.body.style.overflow).toBe("hidden");
    fireEvent(dialog, new Event("cancel"));
    expect(trigger).toHaveFocus();
    expect(document.body.style.overflow).toBe("");
    await user.click(trigger);
    await user.click(within(dialog).getByRole("link", { name: "Overview" }));
    expect(trigger).toHaveFocus();
    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "Close navigation" }));
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
  });
  it("closes on desktop transition, restores overflow and focuses visible content", async () => {
    document.body.style.overflow = "scroll";
    render(<AppShell>Content</AppShell>);
    await userEvent.click(
      screen.getByRole("button", { name: "Open navigation" }),
    );
    act(() => setDesktop(true));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("scroll");
    expect(screen.getByRole("main")).toHaveFocus();
  });
  it("does not open a modal when desktop is already active", async () => {
    setDesktop(true);
    document.body.style.overflow = "auto";
    const show = vi.spyOn(HTMLDialogElement.prototype, "showModal");
    render(<AppShell>Content</AppShell>);
    await userEvent.click(
      screen.getByRole("button", { name: "Open navigation" }),
    );
    expect(show).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("auto");
    expect(screen.getByRole("main")).toHaveFocus();
    show.mockRestore();
  });
  it("dismisses on backdrop, restores overflow and returns focus to the trigger", async () => {
    document.body.style.overflow = "clip";
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    await userEvent.click(trigger);
    fireEvent.click(screen.getByRole("dialog"));
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.body.style.overflow).toBe("clip");
  });
});
