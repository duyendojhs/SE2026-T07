import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import HomePage from "@/app/(workspace)/page";
import NotFound from "@/app/not-found";
import { navigation } from "@/shared/config/navigation";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
describe("foundation shell", () => {
  it("renders landmarks, content and the valid active destination", () => {
    render(
      <AppShell>
        <HomePage />
      </AppShell>,
    );
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("banner")).toBeVisible();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Overview",
    );
    expect(
      screen.getByRole("link", { name: "Skip to content" }),
    ).toHaveAttribute("href", "#main-content");
    expect(navigation.map((item) => item.href)).toEqual(["/"]);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      screen.getByText("No repository data is connected or displayed."),
    ).toBeVisible();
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
  });
  it("offers recovery for unknown routes", () => {
    render(<NotFound />);
    expect(
      screen.getByRole("link", { name: "Return to overview" }),
    ).toHaveAttribute("href", "/");
  });
});
