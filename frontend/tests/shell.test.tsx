import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { usePathname } from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import { navigation } from "@/shared/config/navigation";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { ME_READY, type MockResult } from "./mockApi";
import { setDesktop } from "./setup";

vi.mock("next/navigation", () => ({ usePathname: vi.fn(() => "/") }));

function navigationDialog(): HTMLDialogElement {
  const dialog =
    document.querySelector<HTMLDialogElement>("#mobile-navigation");
  if (!dialog) throw new Error("Mobile navigation dialog is missing");
  return dialog;
}

// The header asks who is signed in; keep that request off the network.
beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>(() => {})),
  );
});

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
      "/coaching",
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
    const menu = within(
      screen.getByRole("navigation", { name: "Main navigation" }),
    );
    for (const item of navigation) {
      const link = menu.getByRole("link", { name: item.label });
      if (item.href !== "/") expect(link).not.toHaveAttribute("aria-current");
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
    fireEvent.pointerDown(dialog);
    fireEvent.pointerUp(dialog);
    fireEvent.click(dialog);
    expect(dialog.open).toBe(false);
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.body.style.overflow).toBe("clip");
  });
  it("makes desktop and mobile navigation scrollable and insets main focus ring", () => {
    render(<AppShell>Content</AppShell>);
    const aside = document.querySelector("aside");
    // The menu scrolls, not the sidebar: the account panel must not be cut.
    expect(within(aside!).getByRole("navigation")).toHaveClass(
      "overflow-y-auto",
    );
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
  it("stays open when a drag from the panel ends on the backdrop", async () => {
    render(<AppShell>Content</AppShell>);
    await userEvent.click(
      screen.getByRole("button", { name: "Open navigation" }),
    );
    const dialog = navigationDialog();
    fireEvent.pointerDown(within(dialog).getByText("Project Coach"));
    fireEvent.pointerUp(dialog);
    fireEvent.click(dialog);
    expect(dialog.open).toBe(true);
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

describe("session check", () => {
  afterEach(() => vi.unstubAllGlobals());

  const failure = { status: 500, body: { detail: "Database unavailable" } };

  /** Every session request waits until the test answers it. */
  function session() {
    const answers: Array<(response: Response) => void> = [];
    const calls = vi.fn(
      () => new Promise<Response>((resolve) => answers.push(resolve)),
    );
    vi.stubGlobal("fetch", calls);
    render(
      <main id="main-content" tabIndex={-1}>
        <RequireTenant>{() => <p>Page content</p>}</RequireTenant>
      </main>,
    );
    return {
      calls,
      answer: ({ status = 200, body }: MockResult) =>
        act(async () => answers.shift()!(Response.json(body, { status }))),
    };
  }

  it("announces a failure each time and keeps focus on Retry", async () => {
    const { answer, calls } = session();
    await answer(failure);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Workspace unavailable");
    expect(alert).toHaveTextContent("Your workspace could not be opened.");
    expect(document.body).toHaveFocus();

    const user = userEvent.setup();
    const retry = screen.getByRole("button", { name: "Retry" });
    await user.click(retry);
    expect(screen.getByRole("status")).toHaveTextContent("Retrying…");
    expect(retry).toHaveAttribute("aria-disabled", "true");
    await user.click(retry);
    expect(calls.mock.calls).toHaveLength(2);

    await answer(failure);
    expect(screen.getByRole("alert")).not.toBe(alert);
    expect(retry).toHaveFocus();
  });

  it.each([
    ["success", { body: ME_READY }, "main"],
    ["a missing sign-in", { status: 401, body: {} }, "Sign in required"],
    [
      "no workspace",
      { body: { ...ME_READY, authorized: false, tenant_slug: null } },
      "No workspace authorized",
    ],
  ])("moves focus on after Retry ends in %s", async (_name, reply, target) => {
    const { answer } = session();
    await answer(failure);
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Retry" }));
    await answer(reply);
    expect(
      target === "main"
        ? screen.getByRole("main")
        : screen.getByRole("heading", { name: target }),
    ).toHaveFocus();
  });

  it("does not take focus on the first load", async () => {
    const { answer } = session();
    await answer({ status: 401, body: {} });
    expect(document.body).toHaveFocus();
  });
});
