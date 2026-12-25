import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/login/page";
import { SIDEBAR_KEY } from "@/shared/components/layout/sidebarPreference";
import { stubApi } from "./mockApi";

const stored = new Map<string, string>();

beforeEach(() => {
  stored.clear();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
    removeItem: (key: string) => stored.delete(key),
  });
});

afterEach(() => vi.unstubAllGlobals());

describe("sign-in page", () => {
  function renderPage(): void {
    stubApi({
      "GET /api/v1/auth/mode": () => ({ body: { demo_mode: false } }),
    });
    render(<LoginPage />);
  }

  it("has its own skip link and main landmark, and no workspace menu", () => {
    renderPage();

    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(
      screen.getByRole("link", { name: "Skip to content" }),
    ).toHaveAttribute("href", "#main-content");
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.queryByRole("contentinfo")).toBeNull();
    // Nothing here leads into the workspace.
    expect(
      screen.getAllByRole("link").map((link) => link.getAttribute("href")),
    ).toEqual([
      "#main-content",
      expect.stringMatching(/\/api\/v1\/auth\/github\/login$/),
      "/privacy",
    ]);
  });

  it("puts signing in first and says what the product does", () => {
    renderPage();

    const headings = screen
      .getAllByRole("heading")
      .map((heading) => heading.textContent);
    expect(headings[0]).toBe("Sign in");
    expect(screen.getByRole("main")).toHaveTextContent(
      "Source code, patches, diffs and comment bodies are never stored.",
    );
    expect(screen.getByRole("main")).toHaveTextContent(
      "Individuals are never ranked or scored.",
    );
  });

  it("leads with the design's headline and marks the GitHub button", () => {
    renderPage();

    expect(
      screen.getByRole("heading", {
        name: "Calm, evidence-first visibility for student teams.",
      }),
    ).toBeVisible();
    // The mark is decoration: the link keeps its name.
    const github = screen.getByRole("link", { name: "Sign in with GitHub" });
    expect(github.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByTestId("product-mark")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
    expect(screen.queryByText("PC")).toBeNull();
    expect(screen.getByText("Project Coach")).toBeVisible();
  });

  it("shows a drawing and nothing that looks like a figure", () => {
    renderPage();

    const drawing = screen.getByTestId("branch-drawing");
    expect(drawing).toHaveAttribute("aria-hidden", "true");
    expect(drawing).toHaveTextContent("");
    expect(screen.queryByText("Example only")).toBeNull();
    expect(screen.getByRole("main")).not.toHaveTextContent(/\d|Median/);
  });

  it("opens the cookie dialog and leaves a collapsed sidebar collapsed", () => {
    stored.set(SIDEBAR_KEY, "collapsed");
    renderPage();

    fireEvent.click(screen.getByRole("button", { name: "Cookie details" }));
    const dialog = screen.getByRole("dialog", { hidden: true });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Save", hidden: true }),
    );

    expect(stored.get(SIDEBAR_KEY)).toBe("collapsed");
  });
});
