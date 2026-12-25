import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "@/app/(workspace)/progress/page";
import { ME_READY } from "./mockApi";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const CLOSURE_LABEL = "Issues by latest recorded closure";
const CLOSURE_NOTE =
  "Counts use each issue’s currently stored closure date. Reopening an issue removes its earlier closure from this view. Closing it again counts only the latest closure.";

const week = (
  week_start: string,
  week_end: string,
  issues_opened: number,
  issues_closed: number,
  prs_merged: number,
) => ({ week_start, week_end, issues_opened, issues_closed, prs_merged });

const historicalDates = ["10-15", "10-22", "10-29", "11-05", "11-12"].map(
  (day) => `2026-${day}T12:00:00.123456+00:00`,
);
const currentDates = ["11-12", "11-19", "11-26", "12-03", "12-10"].map(
  (day) => `2026-${day}T12:00:00.123456+00:00`,
);

function makePayload(
  series: ReturnType<typeof week>[],
  asOf: string,
): Record<string, unknown> {
  return {
    as_of: asOf,
    weeks: 4,
    series,
    milestones: [],
    has_milestones: false,
    scope_change: {
      key: "scope_change",
      value: null,
      as_of: asOf,
      n: 0,
      unit: "issues",
      weak_signal: true,
      meta: { window_days: 7, status: "unknown" },
    },
    throughput_fallback: null,
  };
}

const historicalPayload = makePayload(
  [
    week(historicalDates[0], historicalDates[1], 0, 0, 0),
    week(historicalDates[1], historicalDates[2], 1, 2, 0),
    week(historicalDates[2], historicalDates[3], 8, 0, 0),
    week(historicalDates[3], historicalDates[4], 0, 3, 1),
  ],
  historicalDates[4],
);

const currentPayload = makePayload(
  [
    week(currentDates[0], currentDates[1], 0, 0, 0),
    week(currentDates[1], currentDates[2], 0, 1, 0),
    week(currentDates[2], currentDates[3], 0, 0, 0),
    week(currentDates[3], currentDates[4], 0, 4, 2),
  ],
  currentDates[4],
);

function stubProgress() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      const url = new URL(input);
      if (url.pathname === "/api/v1/me") return Response.json(ME_READY);
      if (url.pathname === "/api/v1/tenants/acme/progress") {
        return Response.json(
          url.searchParams.has("as_of") ? historicalPayload : currentPayload,
        );
      }
      throw new Error(`Unexpected request: ${url}`);
    }),
  );
}

describe("RepoReplay closure metric disclosure", () => {
  it("labels closures as latest recorded dates and keeps the reopening caveat visible across weeks", async () => {
    const user = userEvent.setup();
    stubProgress();
    render(<ProgressPage />);

    const table = await screen.findByTestId("weekly-progress-table");
    expect(
      within(table).getByRole("columnheader", { name: "Issues closed" }),
    ).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Repo Replay" }));
    const radios = await screen.findAllByRole("radio");
    expect(radios).toHaveLength(8);
    expect(radios[7]).toBeChecked();

    const replayRegion = screen.getByRole("region", { name: /selected week/i });
    expect(
      within(replayRegion).queryByText("Issues closed", { selector: "dt" }),
    ).not.toBeInTheDocument();

    const closureLabel = within(replayRegion).getByText(CLOSURE_LABEL, {
      selector: "dt",
    });
    expect(closureLabel).toBeVisible();
    const closureCount = closureLabel.nextElementSibling as HTMLElement;
    expect(closureCount).toHaveTextContent(/^4$/);
    expect(closureCount).toHaveAccessibleDescription(CLOSURE_NOTE);
    expect(within(replayRegion).getByText(CLOSURE_NOTE)).toBeVisible();

    // Historical week with non-zero recorded closures.
    await user.click(radios[1]);
    expect(radios[1]).toBeChecked();
    expect(
      within(replayRegion).getByText(CLOSURE_LABEL, { selector: "dt" }),
    ).toBeVisible();
    expect(closureLabel.nextElementSibling).toHaveTextContent(/^2$/);
    expect(closureLabel.nextElementSibling).toHaveAccessibleDescription(
      CLOSURE_NOTE,
    );
    expect(within(replayRegion).getByText(CLOSURE_NOTE)).toBeVisible();

    // Historical week with zero recorded closures.
    await user.click(radios[2]);
    expect(radios[2]).toBeChecked();
    expect(closureLabel.nextElementSibling).toHaveTextContent(/^0$/);
    expect(within(replayRegion).getByText(CLOSURE_NOTE)).toBeVisible();

    // Existing FR-24 table remains unchanged.
    const lastRowCells = within(
      within(table).getAllByRole("row")[4],
    ).getAllByRole("cell");
    expect(lastRowCells[2]).toHaveTextContent("4");
  });
});

describe("RepoReplay while the page works", () => {
  // Eight weeks, as the page asks by default: Replay is given a cut of them.
  const earlier = historicalPayload.series as ReturnType<typeof week>[];
  const eightWeeks = {
    ...currentPayload,
    weeks: 8,
    series: [...earlier, ...(currentPayload.series as typeof earlier)],
  };

  it("stays open on its week when Export fails", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const url = new URL(input);
        if (url.pathname === "/api/v1/me") return Response.json(ME_READY);
        if (url.pathname.endsWith("/progress.md")) {
          return Response.json({ detail: "x" }, { status: 500 });
        }
        return Response.json(
          url.searchParams.has("as_of") ? historicalPayload : eightWeeks,
        );
      }),
    );
    render(<ProgressPage />);

    const replay = await screen.findByRole("button", { name: "Repo Replay" });
    await user.click(replay);
    const radios = await screen.findAllByRole("radio", { name: /^Week/ });
    await user.click(radios[1]);
    await user.click(screen.getByRole("button", { name: "Export Markdown" }));
    await screen.findByRole("alert");

    expect(replay).toHaveAttribute("aria-expanded", "true");
    expect(radios[1]).toBeChecked();
  });
});

describe("Progress on a narrow screen", () => {
  it("says that the weekly table scrolls, only when it does", async () => {
    stubProgress();
    let wide = 320;
    vi.spyOn(Element.prototype, "scrollWidth", "get").mockImplementation(
      () => wide,
    );
    vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(320);
    render(<ProgressPage />);

    const region = await screen.findByRole("region", {
      name: "Weekly progress table",
    });
    const hint = "Scroll sideways to see all columns.";
    expect(screen.queryByText(hint)).not.toBeInTheDocument();
    wide = 600;
    act(() => {
      window.dispatchEvent(new Event("resize"));
    });
    expect(screen.getByText(hint)).toBeVisible();
    expect(region).toHaveAccessibleDescription(hint);
  });

  it("draws the week buttons of Replay with a border that can be seen", async () => {
    const user = userEvent.setup();
    stubProgress();
    render(<ProgressPage />);

    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    const radios = await screen.findAllByRole("radio", { name: /^Week/ });
    expect(radios[0]).toHaveClass("border-[var(--control-border)]");
  });
});
