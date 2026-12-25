import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/shared/components/layout/AppShell";
import { Contents } from "@/shared/components/layout/Contents";
import { navigation, navigationGroups } from "@/shared/config/navigation";

vi.mock("next/navigation", () => ({ usePathname: vi.fn(() => "/") }));

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>(() => {})),
  );
});

function sidebar(): ReturnType<typeof within> {
  return within(document.querySelector("aside")!);
}

function shortcut(target: Element, keys: KeyboardEventInit = {}): boolean {
  return fireEvent.keyDown(target, { key: "b", ctrlKey: true, ...keys });
}

const collapsed = (): boolean =>
  sidebar().queryByRole("button", { name: "Expand sidebar" }) !== null;

describe("sidebar", () => {
  it("has five open groups and keeps every name when collapsed", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    for (const { title } of navigationGroups) {
      expect(sidebar().getByRole("button", { name: title })).toHaveAttribute(
        "aria-expanded",
        "true",
      );
    }

    await user.click(
      sidebar().getByRole("button", { name: "Collapse sidebar" }),
    );

    for (const { label } of navigation) {
      expect(sidebar().getByRole("link", { name: label })).toBeVisible();
    }
    expect(
      sidebar().queryByRole("button", { name: "Collaboration" }),
    ).not.toBeInTheDocument();
  });

  it("closes a group, and shows its links again when collapsed", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    const group = sidebar().getByRole("button", { name: "Collaboration" });

    await user.click(group);
    expect(group).toHaveAttribute("aria-expanded", "false");
    expect(
      sidebar().queryByRole("link", { name: "Contribution map" }),
    ).not.toBeInTheDocument();

    await user.click(
      sidebar().getByRole("button", { name: "Collapse sidebar" }),
    );
    expect(
      sidebar().getByRole("link", { name: "Contribution map" }),
    ).toBeVisible();
  });

  it("names a collapsed link on keyboard focus and pointer hover", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    shortcut(document.body);
    const link = sidebar().getByRole("link", { name: "Findings" });

    act(() => link.focus());
    expect(screen.getByRole("tooltip")).toHaveTextContent("Findings");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();

    await user.hover(link);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Findings");
    await user.unhover(link);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("toggles on Ctrl+B and keeps the browser from acting on it", () => {
    render(<AppShell>Content</AppShell>);
    expect(shortcut(document.body)).toBe(false);
    expect(collapsed()).toBe(true);
    shortcut(document.body, { key: "B" });
    expect(collapsed()).toBe(false);
  });

  it.each([
    ["shift", { shiftKey: true }],
    ["alt", { altKey: true }],
    ["meta", { metaKey: true }],
    ["no modifier", { ctrlKey: false }],
    ["a held key", { repeat: true }],
  ])("ignores B with %s", (_name, keys) => {
    render(<AppShell>Content</AppShell>);
    expect(shortcut(document.body, keys)).toBe(true);
    expect(collapsed()).toBe(false);
  });

  it("ignores Ctrl+B while the user types in a field", () => {
    render(
      <AppShell>
        <input aria-label="Name" />
        <textarea aria-label="Notes" />
        <select aria-label="Metric" />
        <div contentEditable suppressContentEditableWarning>
          <span>Editable text</span>
        </div>
      </AppShell>,
    );
    for (const field of [
      screen.getByLabelText("Name"),
      screen.getByLabelText("Notes"),
      screen.getByLabelText("Metric"),
      screen.getByText("Editable text"),
    ]) {
      expect(shortcut(field)).toBe(true);
    }
    expect(collapsed()).toBe(false);
  });
});

describe("collapsed tooltip", () => {
  it("stays when the pointer goes back onto a part of its control", async () => {
    const user = userEvent.setup();
    render(<AppShell>Content</AppShell>);
    shortcut(document.body);
    const link = sidebar().getByRole("link", { name: "Findings" });
    await user.hover(link);
    const tooltip = screen.getByRole("tooltip");

    fireEvent.mouseOut(tooltip.parentElement!, {
      relatedTarget: link.querySelector("svg"),
    });
    expect(screen.getByRole("tooltip")).toBe(tooltip);
  });
});

describe("footer", () => {
  it("states what is read and links to the privacy pages", () => {
    render(<AppShell>Content</AppShell>);
    const footer = within(screen.getByRole("contentinfo"));
    expect(footer.getByText("Metadata only · No source code")).toBeVisible();
    for (const [name, href] of [
      ["Privacy", "/privacy"],
      ["Transparency", "/transparency"],
      ["Consents", "/settings/consents"],
    ]) {
      expect(footer.getByRole("link", { name })).toHaveAttribute("href", href);
    }
  });
});

describe("Contents", () => {
  const ITEMS = [
    { id: "first", label: "First part" },
    { id: "second", label: "Second part" },
  ];

  it("marks the section in view and keeps it between sections", () => {
    let report: (entries: [string, boolean][]) => void = () => {};
    const disconnect = vi.fn();
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(callback: IntersectionObserverCallback) {
          report = (entries) =>
            callback(
              entries.map(
                ([id, isIntersecting]) =>
                  ({
                    target: document.getElementById(id),
                    isIntersecting,
                  }) as unknown as IntersectionObserverEntry,
              ),
              this as unknown as IntersectionObserver,
            );
        }
        observe = vi.fn();
        disconnect = disconnect;
      },
    );
    const { unmount } = render(
      <>
        <section id="first" />
        <section id="second" />
        <Contents items={ITEMS} />
      </>,
    );
    const marked = (): string | null =>
      document.querySelector("[aria-current=location]")?.textContent ?? null;
    expect(screen.getByRole("link", { name: "Second part" })).toHaveAttribute(
      "href",
      "#second",
    );
    expect(marked()).toBe("First part");

    act(() => report([["second", true]]));
    expect(marked()).toBe("Second part");
    act(() => report([["second", false]]));
    expect(marked()).toBe("Second part");

    unmount();
    expect(disconnect).toHaveBeenCalled();
  });
});

describe("contents list", () => {
  it("marks the entry that is chosen, also on a page that does not scroll", async () => {
    render(
      <Contents
        items={[
          { id: "one", label: "One" },
          { id: "two", label: "Two" },
        ]}
      />,
    );
    await userEvent.click(screen.getByRole("link", { name: "Two" }));
    expect(screen.getByRole("link", { name: "Two" })).toHaveAttribute(
      "aria-current",
      "location",
    );
    expect(screen.getByRole("link", { name: "One" })).not.toHaveAttribute(
      "aria-current",
    );
  });
});
