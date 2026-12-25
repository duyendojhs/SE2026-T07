import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import {
  RESTORE_SIDEBAR_SCRIPT,
  SIDEBAR_KEY,
} from "@/shared/components/layout/sidebarPreference";

vi.mock("next/navigation", () => ({ usePathname: vi.fn(() => "/") }));

class FakeStorage {
  values = new Map<string, string>();
  full = false;
  getItem = (key: string): string | null => this.values.get(key) ?? null;
  setItem = (key: string, value: string): void => {
    if (this.full) throw new DOMException("full", "QuotaExceededError");
    this.values.set(key, value);
  };
  removeItem = (key: string): void => void this.values.delete(key);
}

let storage: FakeStorage;

beforeEach(() => {
  storage = new FakeStorage();
  vi.stubGlobal("localStorage", storage);
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>(() => {})),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute("data-sidebar");
});

const sidebar = () => within(document.querySelector("aside")!);
const collapsed = (): boolean =>
  sidebar().queryByRole("button", { name: "Expand sidebar" }) !== null;
const toggle = (): boolean =>
  fireEvent.keyDown(document.body, { key: "b", ctrlKey: true });

async function openSettings() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Privacy & Cookies" }));
  const dialog = within(
    screen.getByRole("dialog", { name: "Privacy & Cookie Settings" }),
  );
  return {
    user,
    dialog,
    allow: dialog.getByRole("checkbox", { name: "Allow" }),
    save: dialog.getByRole("button", { name: "Save" }),
  };
}

describe("privacy and cookie settings", () => {
  it("says what is stored, without internal names", async () => {
    render(<AppShell>Content</AppShell>);
    const { dialog, allow } = await openSettings();
    expect(allow).not.toBeChecked();
    const text = screen.getByRole("dialog").textContent!;
    expect(text).toContain("for up to a day");
    expect(text).toContain("at most 10 minutes");
    expect(text).toContain("never sent");
    expect(text).not.toMatch(/gpc|HttpOnly|oauth|session|localStorage/i);
    expect(
      dialog.getByRole("link", { name: /Manage permissions/ }),
    ).toHaveAttribute("href", "/settings/consents");
    expect(
      dialog.getByRole("link", { name: "Full Privacy Policy" }),
    ).toHaveAttribute("href", "/privacy");
  });

  it("stores nothing until the user allows it", async () => {
    render(<AppShell>Content</AppShell>);
    toggle();
    const { user, allow, save } = await openSettings();
    await user.click(allow);
    expect(storage.values.size).toBe(0);
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(storage.values.size).toBe(0);
    await user.click(screen.getByRole("button", { name: "Privacy & Cookies" }));
    expect(screen.getByRole("checkbox", { name: "Allow" })).not.toBeChecked();
    expect(save).not.toBeInTheDocument();
  });

  it("stores the state on Save, follows it, and deletes it on withdrawal", async () => {
    render(<AppShell>Content</AppShell>);
    toggle();
    let settings = await openSettings();
    await settings.user.click(settings.allow);
    await settings.user.click(settings.save);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(storage.getItem(SIDEBAR_KEY)).toBe("collapsed");
    toggle();
    expect(storage.getItem(SIDEBAR_KEY)).toBe("expanded");

    settings = await openSettings();
    expect(settings.allow).toBeChecked();
    await settings.user.click(settings.allow);
    await settings.user.click(settings.save);
    expect(storage.values.size).toBe(0);
    toggle();
    expect(storage.values.size).toBe(0);
  });

  it("starts collapsed when that was stored", () => {
    storage.values.set(SIDEBAR_KEY, "collapsed");
    document.documentElement.setAttribute("data-sidebar", "collapsed");
    render(<AppShell>Content</AppShell>);
    expect(collapsed()).toBe(true);
    expect(document.documentElement).not.toHaveAttribute("data-sidebar");
  });

  it("ignores a value it did not write and does not overwrite it", () => {
    storage.values.set(SIDEBAR_KEY, "{nonsense");
    render(<AppShell>Content</AppShell>);
    expect(collapsed()).toBe(false);
    toggle();
    expect(collapsed()).toBe(true);
    expect(storage.getItem(SIDEBAR_KEY)).toBe("{nonsense");
  });

  it("does not write again after another tab took the permission back", () => {
    storage.values.set(SIDEBAR_KEY, "expanded");
    render(<AppShell>Content</AppShell>);
    storage.values.clear();
    toggle();
    expect(storage.values.size).toBe(0);
  });

  it("works and says so when the browser blocks storage", async () => {
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get: () => {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    render(<AppShell>Content</AppShell>);
    toggle();
    expect(collapsed()).toBe(true);
    const { dialog, allow } = await openSettings();
    expect(allow).toBeDisabled();
    expect(dialog.getByRole("alert")).toHaveTextContent(
      "This browser does not allow saving this preference.",
    );
  });

  it("stays open and says so when storage is full", async () => {
    storage.full = true;
    render(<AppShell>Content</AppShell>);
    const { user, dialog, allow, save } = await openSettings();
    await user.click(allow);
    await user.click(save);
    expect(dialog.getByRole("alert")).toHaveTextContent(
      "This browser does not allow saving this preference.",
    );
    expect(storage.values.size).toBe(0);
  });
});

describe("script that runs before the page is drawn", () => {
  const run = (): void => new Function(RESTORE_SIDEBAR_SCRIPT)();
  const mark = () => document.documentElement.getAttribute("data-sidebar");

  it("marks only a stored collapsed sidebar", () => {
    run();
    expect(mark()).toBeNull();
    storage.values.set(SIDEBAR_KEY, "expanded");
    run();
    expect(mark()).toBeNull();
    storage.values.set(SIDEBAR_KEY, "collapsed");
    run();
    expect(mark()).toBe("collapsed");
  });

  it("does not throw when storage is blocked", () => {
    vi.stubGlobal("localStorage", {
      getItem: () => {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    expect(run).not.toThrow();
  });
});
