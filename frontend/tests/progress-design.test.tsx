import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "@/app/(workspace)/progress/page";
import { ME_READY } from "./mockApi";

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
    usePathname: () => "/progress",
    useSearchParams: () =>
      new URLSearchParams(
        useSyncExternalStore(subscribe, () => window.location.search),
      ),
  };
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/progress");
});

const DAY = 86_400_000;
const END = Date.parse("2026-12-10T12:00:00Z");
const iso = (weeksAgo: number) =>
  new Date(END - weeksAgo * 7 * DAY).toISOString();

const milestone = (name: string, done: number, total: number) => ({
  key: "milestone_completion",
  value: (done / total) * 100,
  as_of: iso(0),
  n: total,
  unit: "percent",
  weak_signal: false,
  meta: {
    milestone: name,
    done,
    total,
    percent: (done / total) * 100,
    label: `${done}/${total} issues`,
    hidden: false,
  },
});

const forecast = (name: string, extra: Record<string, unknown> = {}) => ({
  milestone: name,
  status: "ok",
  remaining: 4,
  weeks_of_data: 8,
  p50_weeks: 2,
  p80_weeks: 3,
  prob_finish_by_deadline: null,
  median_weekly_closes: 2,
  ...extra,
});

const burnup = (name: string, extra: Record<string, unknown> = {}) => ({
  milestone: name,
  due_on: "2027-01-10",
  time_elapsed_percent: 62.5,
  undated_closed_n: 0,
  points: [
    { week_end: iso(1), scope: 8, completed: 2 },
    { week_end: iso(0), scope: 8, completed: 4 },
  ],
  ...extra,
});

function progress(weeks: number, extra: Record<string, unknown> = {}) {
  return {
    as_of: iso(0),
    weeks,
    series: Array.from({ length: weeks }, (_, index) => ({
      week_start: iso(weeks - index),
      week_end: iso(weeks - index - 1),
      issues_opened: 1,
      issues_closed: 2,
      prs_merged: 3,
      first_review_median_hours: index === 0 ? null : 5.25,
      first_review_n: index === 0 ? 0 : 4,
    })),
    milestones: [milestone("Sprint 1", 4, 8)],
    milestone_forecasts: [forecast("Sprint 1")],
    burnup: [burnup("Sprint 1")],
    has_milestones: true,
    scope_change: {
      key: "scope_change",
      value: 1,
      as_of: iso(0),
      n: 8,
      unit: "issues",
      meta: { window_days: 7, status: "known" },
    },
    throughput_fallback: null,
    ...extra,
  };
}

function stub(answer: (url: URL) => Response | Promise<Response>) {
  const requests: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      const url = new URL(input);
      if (url.pathname === "/api/v1/me") return Response.json(ME_READY);
      requests.push(url.search);
      return answer(url);
    }),
  );
  return requests;
}

const serve = (extra: Record<string, unknown> = {}) =>
  stub((url) =>
    Response.json(progress(Number(url.searchParams.get("weeks") ?? 4), extra)),
  );

const window_ = (name: string) =>
  within(screen.getByRole("group", { name: "Time window" })).getByRole(
    "button",
    { name },
  );
const table = () => screen.getByTestId("weekly-progress-table");

describe("progress time window", () => {
  it("shows eight weeks on a clean address and asks for another window", async () => {
    const requests = serve();
    render(<ProgressPage />);

    await screen.findByRole("heading", { name: /^Last 8 weeks/ });
    expect(window_("8w")).toHaveAttribute("aria-pressed", "true");
    expect(window.location.search).toBe("");

    await userEvent.click(window_("22w"));
    await screen.findByRole("heading", { name: /^Last 22 weeks/ });
    expect(window.location.search).toBe("?weeks=22");

    // Four weeks is the API's own default, so it sends no parameter.
    await userEvent.click(window_("4w"));
    await screen.findByRole("heading", { name: /^Last 4 weeks/ });
    expect(window.location.search).toBe("?weeks=4");
    expect(requests).toEqual(["?weeks=8", "?weeks=22", ""]);
  });

  it("keeps the old figures and their label while a window loads", async () => {
    stub((url) =>
      url.searchParams.get("weeks") === "22"
        ? new Promise<Response>(() => {})
        : Response.json(progress(8)),
    );
    render(<ProgressPage />);
    await screen.findByTestId("weekly-progress-table");

    await userEvent.click(window_("22w"));

    expect(screen.getByText("Updating…")).toBeVisible();
    expect(
      screen.getByRole("heading", { name: /^Last 8 weeks/ }),
    ).toBeVisible();
  });

  it("says so when a new window cannot be loaded, keeping the figures", async () => {
    stub((url) =>
      url.searchParams.get("weeks") === "22"
        ? Response.json({ detail: "Down" }, { status: 500 })
        : Response.json(progress(8)),
    );
    render(<ProgressPage />);
    await screen.findByTestId("weekly-progress-table");

    await userEvent.click(window_("22w"));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "These figures could not be refreshed. The server had a problem.",
    );
    expect(
      screen.getByRole("heading", { name: /^Last 8 weeks/ }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
  });
});

describe("progress weekly review time", () => {
  it("shows the median with its sample, and no value without a review", async () => {
    serve();
    render(<ProgressPage />);
    await waitFor(() => expect(table()).toBeVisible());

    const rows = within(table()).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("No review");
    expect(rows[0]).not.toHaveTextContent("0 h");
    expect(rows[1]).toHaveTextContent("5.25 h (n = 4)");
  });

  it("says when nothing happened in the window", async () => {
    serve({
      series: progress(4).series.map((week) => ({
        ...week,
        issues_opened: 0,
        issues_closed: 0,
        prs_merged: 0,
      })),
    });
    render(<ProgressPage />);
    expect(
      await screen.findByText("No activity is recorded in these weeks."),
    ).toBeVisible();
  });
});

describe("progress burn-up", () => {
  it("draws the range and calls it a range that can be wrong", async () => {
    serve();
    render(<ProgressPage />);

    await screen.findByRole("heading", { name: "When might Sprint 1 finish?" });
    expect(screen.getByTestId("forecast-range")).toBeInTheDocument();
    expect(screen.getByText(/can be wrong and is not a promise/)).toBeVisible();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.queryByText(/no close time/)).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/will finish/i);
  });

  it("draws no range below six weeks of history and says why", async () => {
    serve({
      milestone_forecasts: [
        forecast("Sprint 1", {
          status: "weak_signal",
          weeks_of_data: 5,
          p50_weeks: null,
          p80_weeks: null,
        }),
      ],
    });
    render(<ProgressPage />);

    await screen.findByRole("heading", { name: "When might Sprint 1 finish?" });
    expect(screen.queryByTestId("forecast-range")).not.toBeInTheDocument();
    expect(
      screen.getAllByText(
        "No forecast range yet: 5 of the 6 weeks of history it needs.",
      )[0],
    ).toBeVisible();
    expect(screen.queryByText(/not a promise/)).not.toBeInTheDocument();
  });

  it("shows one milestone at a time, starting with unfinished work", async () => {
    serve({
      milestones: [milestone("Done", 3, 3), milestone("Sprint 2", 1, 6)],
      milestone_forecasts: [
        forecast("Done", { status: "complete", remaining: 0 }),
        forecast("Sprint 2"),
      ],
      burnup: [burnup("Done"), burnup("Sprint 2", { undated_closed_n: 2 })],
    });
    render(<ProgressPage />);

    const choice = await screen.findByRole("combobox", { name: "Milestone" });
    expect(choice).toHaveValue("Sprint 2");
    expect(screen.getByText(/no close time \(2\)/)).toBeVisible();

    await userEvent.selectOptions(choice, "Done");
    expect(
      screen.getByRole("heading", { name: "Done is complete" }),
    ).toBeVisible();
    expect(screen.queryByTestId("forecast-range")).not.toBeInTheDocument();
  });

  it("marks the time passed on a bar only when there is a due date", async () => {
    serve({
      milestones: [milestone("Sprint 1", 4, 8), milestone("Open", 1, 6)],
      burnup: [
        burnup("Sprint 1"),
        burnup("Open", { due_on: null, time_elapsed_percent: null }),
      ],
    });
    render(<ProgressPage />);

    const bars = await screen.findAllByRole("progressbar");
    expect(bars[0]).toHaveAttribute(
      "aria-valuetext",
      "4 of 8 done (50%), Time passed: 63%",
    );
    expect(bars[1]).toHaveAttribute("aria-valuetext", "1 of 6 done (17%)");
    expect(screen.getAllByTestId("progress-marker")).toHaveLength(1);
  });

  it("shows the range instead of a status, and no mark once all is closed", async () => {
    serve({
      milestones: [milestone("Done", 3, 3), milestone("Sprint 2", 1, 6)],
      milestone_forecasts: [
        forecast("Done", { status: "complete", remaining: 0 }),
        forecast("Sprint 2"),
      ],
      burnup: [burnup("Done"), burnup("Sprint 2")],
    });
    render(<ProgressPage />);

    const [done, open] = await screen.findAllByRole("progressbar");
    expect(done).toHaveAttribute("aria-valuetext", "3 of 3 done (100%)");
    expect(open.getAttribute("aria-valuetext")).toContain("Time passed");
    expect(screen.getAllByTestId("progress-marker")).toHaveLength(1);
    expect(screen.getByText("2–3 weeks")).toBeVisible();
    expect(screen.queryByText(/^ok$/i)).not.toBeInTheDocument();
    expect(screen.getByText("Complete")).toBeVisible();
    expect(
      within(table()).getAllByRole("row")[1].querySelector("time"),
    ).toHaveTextContent(/^[A-Z][a-z]{2} \d{1,2} \(\d{4}-\d{2}-\d{2}\)$/);
  });

  it("has no chart without a milestone", async () => {
    serve({
      milestones: [],
      milestone_forecasts: [],
      burnup: [],
      has_milestones: false,
      throughput_fallback: {
        reason: "No milestones found; showing weekly throughput instead.",
        metric: {
          key: "throughput_per_week",
          value: 1,
          as_of: iso(0),
          n: 1,
          unit: "prs/week",
          meta: {},
        },
      },
    });
    render(<ProgressPage />);

    await screen.findByText(
      "No milestones found; showing weekly throughput instead.",
    );
    expect(screen.queryByText(/When might|is complete/)).toBeNull();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("still shows deadline probability when P50/P80 range is unavailable", async () => {
    serve({
      milestones: [milestone("Sprint Slow", 1, 76)],
      milestone_forecasts: [
        forecast("Sprint Slow", {
          remaining: 75,
          weeks_of_data: 8,
          p50_weeks: null,
          p80_weeks: null,
          prob_finish_by_deadline: 0.256,
        }),
      ],
      burnup: [burnup("Sprint Slow")],
    });
    render(<ProgressPage />);

    await screen.findByText(/Finish-by-deadline probability:/);
    expect(screen.getByText("26%")).toBeVisible();
  });
});

describe("progress replay with a longer window", () => {
  it("builds the replay from the last four weeks on screen", async () => {
    const requests = stub((url) =>
      Response.json(
        url.searchParams.has("as_of")
          ? {
              ...progress(4),
              as_of: iso(4),
              series: progress(8).series.slice(0, 4),
            }
          : progress(22),
      ),
    );
    window.history.replaceState(null, "", "/progress?weeks=22");
    render(<ProgressPage />);
    await screen.findByTestId("weekly-progress-table");

    await userEvent.click(screen.getByRole("button", { name: "Repo Replay" }));

    expect(await screen.findAllByRole("radio")).toHaveLength(8);
    expect(new URLSearchParams(requests[1]).get("as_of")).toBe(iso(4));
  });
});
