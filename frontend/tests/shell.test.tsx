import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { usePathname } from "next/navigation";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import { navigation } from "@/shared/config/navigation";
import { setDesktop } from "./setup";

vi.mock("next/navigation", () => ({ usePathname: vi.fn(() => "/") }));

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
      "/simulator",
      "/progress",
      "/findings",
      "/contribution-map",
      "/collaboration-graph",
      "/weekly-summary",
      "/pulse",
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
  it("makes desktop and mobile navigation scrollable and insets main focus ring", () => {
    render(<AppShell>Content</AppShell>);
    const aside = document.querySelector("aside");
    expect(aside).toHaveClass("overflow-y-auto");
    const dialog = navigationDialog();
    expect(dialog).toHaveClass("p-0", "border-0");
    expect(dialog.firstElementChild).toHaveClass("overflow-y-auto");
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    expect(main).toHaveAttribute("tabindex", "-1");
    expect(main).toHaveClass("focus-visible:outline-offset-[-4px]");
  });
  it("keeps the mobile drawer open when clicking inside the panel", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    const dialog = navigationDialog();
    await user.click(trigger);
    expect(dialog.open).toBe(true);
    await user.click(
      within(dialog).getByText("Metadata-only collaboration insights"),
    );
    expect(dialog.open).toBe(true);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(document.body.style.overflow).toBe("hidden");
  });
  it("marks nested routes active in both desktop and mobile navigation", async () => {
    vi.mocked(usePathname).mockReturnValue("/findings/f-1");
    try {
      const user = userEvent.setup();
      render(<AppShell>Content</AppShell>);
      const aside = document.querySelector("aside");
      if (!aside) throw new Error("Desktop sidebar is missing");
      expect(
        within(aside).getByRole("link", { name: "Findings" }),
      ).toHaveAttribute("aria-current", "page");
      expect(
        within(aside).getByRole("link", { name: "Overview" }),
      ).not.toHaveAttribute("aria-current");
      await user.click(screen.getByRole("button", { name: "Open navigation" }));
      const dialog = navigationDialog();
      expect(
        within(dialog).getByRole("link", { name: "Findings" }),
      ).toHaveAttribute("aria-current", "page");
    } finally {
      vi.mocked(usePathname).mockReturnValue("/");
    }
  });
  it("restores body overflow when unmounted with the drawer open", async () => {
    document.body.style.overflow = "scroll";
    const user = userEvent.setup();
    const { unmount } = render(<AppShell>Content</AppShell>);
    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    expect(document.body.style.overflow).toBe("hidden");
    unmount();
    expect(document.body.style.overflow).toBe("scroll");
  });
  it("closes and restores focus when choosing a non-active drawer link", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    const dialog = navigationDialog();
    await user.click(trigger);
    await user.click(within(dialog).getByRole("link", { name: "Privacy" }));
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
    expect(document.body.style.overflow).toBe("");
  });
});
