import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import HomePage from "@/app/(workspace)/page";
import { ME_READY } from "./mockApi";

// The first choice of consents has its own tests; here only the dashboard asks.
vi.mock("@/features/consents/ConsentOnboarding", () => ({
  ConsentOnboarding: () => null,
}));

// The router keeps useSearchParams in step with history; this stands in for it.
vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  const subscribe = (change: () => void): (() => void) => {
    const push = window.history.pushState.bind(window.history);
    window.history.pushState = (...args) => {
      push(...args);
      change();
    };
    window.addEventListener("popstate", change);
    return () => {
      window.history.pushState = push;
      window.removeEventListener("popstate", change);
    };
  };
  return {
    usePathname: () => "/",
    useSearchParams: () =>
      new URLSearchParams(
        useSyncExternalStore(subscribe, () => window.location.search),
      ),
  };
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const metric = (key: string, value: number) => ({
  key,
  value,
  as_of: "2026-12-10T12:00:00+00:00",
  n: 9,
  unit: "count",
});

function dashboard(
  weeks: number,
  merged: number,
  extra: Record<string, unknown> | null = {},
) {
  return {
    as_of: "2026-12-10T12:00:00+00:00",
    kpis: {
      prs_awaiting_review: metric("prs_awaiting_review", 3),
      stale_issue_count: metric("stale_issue_count", 2),
      milestone_completion: metric("milestone_completion", 40),
      review_concentration_hhi: metric("review_concentration_hhi", 0.4),
    },
    has_milestones: true,
    milestone_fallback: null,
    top_findings: [],
    ...(extra === null
      ? {}
      : {
          analytics: {
            weeks,
            window_start: "",
            window_end: "",
            weekly: [
              {
                week_start: "a",
                week_end: "b",
                prs_merged: 5,
                issues_opened: 1,
                issues_closed: 4,
                first_review_median_hours: 6,
                first_review_n: 5,
              },
            ],
            totals: { prs_merged: merged, issues_opened: 7, issues_closed: 6 },
            findings_by_rule: [
              { rule_id: "wip_limit", severity: "high", count: 2 },
              { rule_id: "stale_pr", severity: "warning", count: 3 },
            ],
            ...extra,
          },
        }),
  };
}

const repo = (id: string, name: string) => ({
  id,
  full_name: name,
  sync_status: "ready",
  last_synced_at: null,
});

function stub(options: {
  dashboard?: (weeks: string) => Response | Promise<Response>;
  repos?: unknown[];
  me?: () => Response;
  sync?: () => Response;
}) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input));
      calls.push(url.pathname + url.search);
      if (url.pathname === "/api/v1/me")
        return options.me?.() ?? Response.json(ME_READY);
      if (url.pathname.endsWith("/sync")) return options.sync!();
      if (url.pathname.endsWith("/repos"))
        return Response.json(options.repos ?? [repo("r1", "org/alpha")]);
      const weeks = url.searchParams.get("weeks") ?? "8";
      return (
        options.dashboard?.(weeks) ??
        Response.json(dashboard(Number(weeks), Number(weeks) * 10))
      );
    }),
  );
  return calls;
}

const merged = () => screen.getByTestId("total-prs-merged");
const window4 = () => screen.getByRole("button", { name: "4w" });

describe("overview time window", () => {
  it("defaults to 8 weeks with a clean address and follows the choice", async () => {
    const calls = stub({});
    render(<HomePage />);
    expect(await screen.findByText("Last 8 weeks")).toBeVisible();
    expect(window.location.search).toBe("");
    expect(calls).toContain("/api/v1/tenants/acme/dashboard");

    await userEvent.click(window4());
    expect(window.location.search).toBe("?weeks=4");
    expect(await screen.findByText("Last 4 weeks")).toBeVisible();
    expect(merged()).toHaveTextContent("40");
    expect(window4()).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(screen.getByRole("button", { name: "8w" }));
    expect(window.location.search).toBe("");
  });

  it("reads the window from the address and ignores an unknown one", async () => {
    window.history.replaceState(null, "", "/?weeks=22");
    stub({});
    const first = render(<HomePage />);
    expect(await screen.findByText("Last 22 weeks")).toBeVisible();
    first.unmount();

    window.history.replaceState(null, "", "/?weeks=9");
    render(<HomePage />);
    expect(await screen.findByText("Last 8 weeks")).toBeVisible();
  });

  it("keeps the old figures and their label until the new ones are here", async () => {
    let release = (): void => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    stub({
      dashboard: async (weeks) => {
        if (weeks === "4") await held;
        return Response.json(dashboard(Number(weeks), Number(weeks) * 10));
      },
    });
    render(<HomePage />);
    await screen.findByText("Last 8 weeks");

    await userEvent.click(window4());
    expect(merged()).toHaveTextContent("80");
    expect(screen.getByText("Last 8 weeks")).toBeVisible();
    expect(screen.getByText("Updating…")).toHaveAttribute("role", "status");

    await act(async () => release());
    await waitFor(() => expect(merged()).toHaveTextContent("40"));
    expect(screen.getByText("Last 4 weeks")).toBeVisible();
    expect(screen.queryByText("Updating…")).toBeNull();
  });
});

describe("overview header", () => {
  it("has the heading while signed out, without any workspace figure", async () => {
    stub({ me: () => Response.json({ detail: "x" }, { status: 401 }) });
    render(<HomePage />);
    await screen.findByRole("heading", { name: "Sign in required" });
    expect(
      screen.getByRole("heading", { level: 1, name: "Overview" }),
    ).toBeVisible();
    expect(screen.queryByRole("group", { name: "Time window" })).toBeNull();
  });

  it("shows the repository and its members and syncs from the header", async () => {
    stub({
      dashboard: () =>
        Response.json(
          dashboard(8, 80, {
            members: { active_n: 4, activity_consent_n: 4 },
          }),
        ),
      sync: () => Response.json({ detail: "x" }, { status: 409 }),
    });
    render(<HomePage />);
    expect(await screen.findByText("· 4 members")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Sync now for org/alpha" }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Sync is already in progress");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(alert.closest("#repositories")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(
      (await screen.findByRole("alert")).closest("#repositories"),
    ).not.toBeNull();
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  it("counts several repositories and leaves sync to their card", async () => {
    stub({ repos: [repo("r1", "org/alpha"), repo("r2", "org/beta")] });
    render(<HomePage />);
    expect(await screen.findByText("2 repositories")).toBeVisible();
    expect(screen.getAllByRole("button", { name: /^Sync now/ })).toHaveLength(
      2,
    );
  });

  it("shows and hides the contents list", async () => {
    stub({});
    render(<HomePage />);
    const toggle = await screen.findByRole("button", { name: "Contents list" });
    const list = () => screen.queryByRole("navigation", { name: "Contents" });
    await waitFor(() => expect(list()).not.toBeNull());
    for (const link of within(list()!).getAllByRole("link")) {
      const id = link.getAttribute("href")!.slice(1);
      expect(document.getElementById(id)).not.toBeNull();
    }
    await userEvent.click(toggle);
    expect(list()).toBeNull();
    expect(toggle).toHaveAttribute("aria-pressed", "false");
  });
});

describe("overview activity summary", () => {
  const show = async (extra: Record<string, unknown> | null) => {
    stub({ dashboard: () => Response.json(dashboard(8, 80, extra)) });
    render(<HomePage />);
    await screen.findByTestId("kpi-prs_awaiting_review");
  };

  it("states facts of the window", async () => {
    await show({});
    expect(merged().parentElement).toHaveTextContent(
      "Merged pull requests (8w)805 in the last week",
    );
    expect(
      screen.getByTestId("total-issues-closed").parentElement,
    ).toHaveTextContent("7 opened in the same weeks");
    expect(screen.queryByTestId("members-sharing")).toBeNull();
    // Open and acknowledged only; the list also shows resolved ones.
    expect(screen.getByText("5 active")).toBeVisible();
    expect(
      screen.getByRole("link", { name: "View all findings →" }),
    ).toHaveAttribute("href", "/findings");
  });

  it.each([
    [4, "4 / 4All members share their activity"],
    [3, "3 / 4Consents"],
  ])("says who shares only as numbers (%i of 4)", async (sharing, text) => {
    await show({ members: { active_n: 4, activity_consent_n: sharing } });
    expect(
      screen.getByTestId("members-sharing").parentElement,
    ).toHaveTextContent(`Members sharing activity${text}`);
  });

  it("works with an answer that has no analytics", async () => {
    await show(null);
    expect(
      screen.getByText("Activity figures are not available yet."),
    ).toBeVisible();
    expect(screen.queryByText(/^Last \d+ weeks$/)).toBeNull();
    expect(
      screen.getByRole("link", { name: "View all findings →" }),
    ).toBeVisible();
    expect(screen.queryByText(/active$/)).toBeNull();
  });
});

describe("overview names for assistive technology", () => {
  it("says what each repeated control is about and what the dot means", async () => {
    stub({ sync: () => new Response(null) });
    render(<HomePage />);
    await screen.findByText("Sync state: Synced");
    for (const label of ["PRs awaiting review", "Stale issues"]) {
      expect(screen.getByText(`for ${label}`, { exact: false })).toBeTruthy();
    }
    const header = screen.getByRole("button", {
      name: "Sync now for org/alpha",
    });
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(() => {}));
    await userEvent.click(header);
    expect(header).toHaveAccessibleName("Syncing… for org/alpha");
  });

  it("keeps the contents column while the figures load", async () => {
    stub({ dashboard: () => new Promise<Response>(() => {}) });
    render(<HomePage />);
    await screen.findByText("Loading dashboard…");
    const title = screen.getByRole("heading", { level: 1 });
    const column = title.closest(".flex-1")!.nextElementSibling!;
    expect(column).toHaveClass("w-48");
    expect(column).toBeEmptyDOMElement();
  });
});

it("draws the charts of its fixture without a React warning", async () => {
  const errors = vi.spyOn(console, "error");
  stub({});
  render(<HomePage />);
  await screen.findByText("Last 8 weeks");
  expect(errors.mock.calls.map((call) => call.join(" "))).toEqual([]);
  errors.mockRestore();
});
