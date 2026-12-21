import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import { navigation } from "@/shared/config/navigation";
import { setDesktop } from "./setup";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

function navigationDialog(): HTMLDialogElement {
  const dialog =
    document.querySelector<HTMLDialogElement>("#mobile-navigation");
  if (!dialog) throw new Error("Mobile navigation dialog is missing");
  return dialog;
}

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
    expect(navigation.map((item) => item.href)).toEqual([
      "/",
      "/progress",
      "/findings",
      "/contribution-map",
      "/collaboration-graph",
      "/weekly-summary",
      "/settings/consents",
      "/transparency",
      "/privacy",
    ]);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    for (const item of navigation) {
      expect(
        screen.getByRole("link", { name: item.label }),
      ).toBeInTheDocument();
      if (item.href !== "/") {
        expect(
          screen.getByRole("link", { name: item.label }),
        ).not.toHaveAttribute("aria-current");
      }
    }
    expect(navigationDialog().open).toBe(false);
    expect(
      screen.getByRole("button", { name: "Open navigation" }),
    ).toHaveAttribute("aria-expanded", "false");
  });
  it("opens, closes and restores focus after cancel and navigation", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    const dialog = navigationDialog();
    await user.click(trigger);
    expect(dialog.open).toBe(true);
    expect(screen.getByRole("dialog")).toBe(dialog);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(document.body.style.overflow).toBe("hidden");
    fireEvent(dialog, new Event("cancel"));
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
    expect(document.body.style.overflow).toBe("");
    await user.click(trigger);
    expect(dialog.open).toBe(true);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await user.click(within(dialog).getByRole("link", { name: "Overview" }));
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
    expect(document.body.style.overflow).toBe("");
    await user.click(trigger);
    expect(dialog.open).toBe(true);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByRole("button", { name: "Close navigation" }));
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
    expect(document.body.style.overflow).toBe("");
  });
  it("closes on desktop transition, restores overflow and focuses visible content", async () => {
    document.body.style.overflow = "scroll";
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    const dialog = navigationDialog();
    await userEvent.click(trigger);
    expect(dialog.open).toBe(true);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(document.body.style.overflow).toBe("hidden");
    act(() => setDesktop(true));
    expect(dialog.open).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.body.style.overflow).toBe("scroll");
    expect(screen.getByRole("main")).toHaveFocus();
  });
  it("does not open a modal when desktop is already active", async () => {
    setDesktop(true);
    document.body.style.overflow = "auto";
    const show = vi.spyOn(HTMLDialogElement.prototype, "showModal");
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    const dialog = navigationDialog();
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(trigger);
    expect(show).not.toHaveBeenCalled();
    expect(dialog.open).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.body.style.overflow).toBe("auto");
    expect(screen.getByRole("main")).toHaveFocus();
    show.mockRestore();
  });
  it("dismisses on backdrop, restores overflow and returns focus to the trigger", async () => {
    document.body.style.overflow = "clip";
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    const dialog = navigationDialog();
    await userEvent.click(trigger);
    expect(dialog.open).toBe(true);
    expect(screen.getByRole("dialog")).toBe(dialog);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(document.body.style.overflow).toBe("hidden");
    fireEvent.click(dialog);
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.body.style.overflow).toBe("clip");
  });
});
