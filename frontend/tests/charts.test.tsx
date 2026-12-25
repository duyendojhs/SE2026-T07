import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AgeBars } from "@/shared/components/charts/AgeBars";
import { BurnUp } from "@/shared/components/charts/BurnUp";
import { PhaseBar } from "@/shared/components/charts/PhaseBar";
import { ProgressBar } from "@/shared/components/charts/ProgressBar";
import { RankedBars } from "@/shared/components/charts/RankedBars";
import { SizeHistogram } from "@/shared/components/charts/SizeHistogram";
import { TrendLine } from "@/shared/components/charts/TrendLine";
import { WeeklyBars } from "@/shared/components/charts/WeeklyBars";

const weeks = ["Dec 4", "Dec 11", "Dec 18"];

function cells(name: string): string[][] {
  const table = screen.getByRole("table", { name });
  return within(table)
    .getAllByRole("row")
    .map((row) => Array.from(row.children, (cell) => cell.textContent ?? ""));
}

const bars = (
  <WeeklyBars
    name="Weekly work"
    weeks={weeks}
    series={[
      { name: "Pull requests", values: [4, 8, 2] },
      { name: "Issues", values: [0, 1, 3] },
    ]}
  />
);

describe("weekly bars", () => {
  it("is named and carries the same numbers in a table", () => {
    render(bars);
    expect(
      screen.getByRole("figure", { name: "Weekly work" }),
    ).toBeInTheDocument();
    expect(cells("Weekly work")).toEqual([
      ["Week", "Pull requests", "Issues"],
      ["Dec 4", "4", "0"],
      ["Dec 11", "8", "1"],
      ["Dec 18", "2", "3"],
    ]);
  });

  it("draws the bars to scale", () => {
    render(bars);
    const heights = screen.getAllByTestId("bar").map((b) => b.style.height);
    expect(heights).toEqual(["50%", "0%", "100%", "12.5%", "25%", "37.5%"]);
  });

  it("is one tab stop whose arrows move between weeks; Escape closes", async () => {
    const user = userEvent.setup();
    render(bars);
    await user.tab();
    const first = screen.getByRole("button", {
      name: "Dec 4, Pull requests: 4, Issues: 0",
    });
    expect(first).toHaveFocus();
    expect(screen.getByTestId("chart-tooltip")).toHaveTextContent("Dec 4");

    await user.keyboard("{ArrowRight}");
    expect(screen.getByTestId("chart-tooltip")).toHaveTextContent("Dec 11");
    await user.keyboard("{End}");
    expect(screen.getByTestId("chart-tooltip")).toHaveTextContent("Dec 18");
    await user.keyboard("{Escape}");
    expect(screen.queryByTestId("chart-tooltip")).toBeNull();

    // The chart was one stop. jsdom applies no CSS, so the phone-only button
    // is the next one here; wider screens do not show it.
    await user.tab();
    expect(screen.getByRole("button", { name: "Show numbers" })).toHaveFocus();
  });

  it("shows the values on a tap and closes on a tap elsewhere", () => {
    render(bars);
    fireEvent.click(screen.getByRole("button", { name: /^Dec 11/ }));
    expect(screen.getByTestId("chart-tooltip")).toHaveTextContent(
      "Pull requests: 8",
    );
    fireEvent.pointerDown(document.body);
    expect(screen.queryByTestId("chart-tooltip")).toBeNull();
  });

  it("bands the week being read, behind the bars", async () => {
    const user = userEvent.setup();
    render(bars);
    await user.tab();
    const week = screen.getByRole("button", { name: /^Dec 4/ });
    const band = "bg-[var(--surface-subtle)]";
    expect(week).toHaveClass(band);
    // Drawn before the bars, so it lies under them.
    expect(
      week.compareDocumentPosition(screen.getAllByTestId("bar")[0]) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(week).not.toHaveClass(band);
  });

  it("has its own empty state", () => {
    render(
      <WeeklyBars
        name="Weekly work"
        weeks={[]}
        series={[
          { name: "Pull requests", values: [] },
          { name: "Issues", values: [] },
        ]}
      />,
    );
    expect(screen.getByText("No weekly data yet")).toBeInTheDocument();
    expect(screen.queryByRole("figure")).toBeNull();
  });
});

const trend = (values: Array<number | null>, n = 3) => (
  <TrendLine
    name="First review wait"
    valueName="Median wait"
    unit="h"
    sampleName="Pull requests"
    points={values.map((value, i) => ({
      label: `W${i + 1}`,
      value,
      n: value === null ? 0 : n,
    }))}
    target={{ value: 24, label: "Agreement" }}
  />
);

describe("trend line", () => {
  it("breaks the line at a week without a value and says so", () => {
    render(trend([10, 20, null, 30, 40]));
    expect(screen.getAllByTestId("trend-line")).toHaveLength(2);
    expect(screen.getAllByTestId("trend-dot")).toHaveLength(4);
    expect(cells("First review wait")[3]).toEqual(["W3", "no data", "0"]);
  });

  it("names the target and keeps it on the same scale", () => {
    render(trend([12, 38]));
    expect(screen.getByText("Agreement: 24 h")).toBeInTheDocument();
    expect(screen.getByTestId("target-line")).toHaveAttribute("y1", "40");
  });

  it("marks a small sample", () => {
    const { unmount } = render(trend([10], 3));
    expect(screen.getByText("Small sample (n = 3)")).toBeInTheDocument();
    expect(screen.queryByTestId("trend-line")).toBeNull();
    unmount();
    render(trend([10, 12], 3));
    expect(screen.queryByText(/Small sample/)).toBeNull();
  });

  it("has its own empty state when no week has a value", () => {
    render(trend([null, null]));
    expect(screen.getByText("No median wait to show yet")).toBeInTheDocument();
  });
});

const phases = (sample: number, p50: number | null) => (
  <PhaseBar
    name="Cycle time"
    sample={sample}
    phases={[
      { name: "Wait for first review", hours: 10 },
      { name: "Review to merge", hours: 5 },
    ]}
    percentiles={{ p50, p75: 30, p90: 38 }}
  />
);

describe("phase bar", () => {
  it("puts both phases and the percentiles on one scale", () => {
    render(phases(20, 16));
    // The axis ends at 40 h.
    const widths = screen.getAllByTestId("phase").map((p) => p.style.width);
    expect(widths).toEqual(["25%", "12.5%"]);
    expect(screen.getByTestId("mark-P50").style.left).toBe("40%");
    expect(screen.getByTestId("mark-P90").style.left).toBe("95%");
    for (const name of ["P50", "P75", "P90"]) {
      expect(screen.getByTestId(`mark-${name}`)).toHaveTextContent(name);
    }
    expect(screen.getByText(/do not add up/)).toBeInTheDocument();
    expect(cells("Cycle time")[3]).toEqual(["P50 of the whole", "16 h"]);
  });

  it("says so when nothing was merged, and marks a small sample", () => {
    const { unmount } = render(phases(0, null));
    expect(
      screen.getByText("No merged pull requests to measure yet"),
    ).toBeInTheDocument();
    unmount();
    render(phases(3, 16));
    expect(screen.getByText("Small sample (n = 3)")).toBeInTheDocument();
  });
});

describe("phase bar marks", () => {
  it.each([0, null])("leaves out a phase of %s hours", (hours) => {
    render(
      <PhaseBar
        name="Cycle time"
        sample={20}
        phases={[
          { name: "Wait for first review", hours },
          { name: "Review to merge", hours: 5 },
        ]}
        percentiles={{ p50: 5, p75: 8, p90: 10 }}
      />,
    );
    const marks = screen.getAllByRole("button");
    expect(marks).toHaveLength(1);
    expect(marks[0]).toHaveAccessibleName("Review to merge, Median 5 h");
    expect(marks[0]).toHaveAttribute("tabindex", "0");
  });
});

describe("ranked bars", () => {
  const item = (key: string, count: number) => ({
    key,
    label: `Kind ${key}`,
    count,
    href: `/findings?rule_id=${key}`,
    level: { name: "Warning", tone: "warning" as const },
  });

  it("orders the rows by count, links each one and draws to scale", () => {
    render(
      <RankedBars
        name="Findings by kind"
        countName="findings"
        items={[item("a", 1), item("b", 4)]}
      />,
    );
    const links = screen.getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/findings?rule_id=b",
      "/findings?rule_id=a",
    ]);
    expect(links[0]).toHaveTextContent("Kind bWarning4");
    expect(
      screen.getAllByTestId("rank-bar").map((bar) => bar.style.width),
    ).toEqual(["100%", "25%"]);
  });

  it("has its own empty state", () => {
    render(
      <RankedBars name="Findings by kind" countName="findings" items={[]} />,
    );
    expect(screen.getByText("No findings now")).toBeInTheDocument();
  });
});

describe("size histogram", () => {
  it("draws the columns to scale and words the warning", () => {
    render(
      <SizeHistogram
        name="Sizes"
        countName="Pull requests"
        buckets={[
          { label: "Under 100", count: 38 },
          { label: "100 to 399", count: 19 },
          { label: "400 or more", count: 0, warning: "Rule limit" },
        ]}
        unknown={2}
      />,
    );
    expect(screen.getAllByTestId("column").map((c) => c.style.height)).toEqual([
      "100%",
      "50%",
      "0%",
    ]);
    expect(cells("Sizes")[3]).toEqual(["400 or more", "0", "Rule limit"]);
    expect(screen.getByText("Size not recorded: 2")).toBeInTheDocument();
  });

  it("has its own empty state", () => {
    render(
      <SizeHistogram
        name="Sizes"
        countName="pull requests"
        buckets={[{ label: "Under 100", count: 0 }]}
      />,
    );
    expect(screen.getByText("No recorded sizes yet")).toBeInTheDocument();
  });
});

describe("age bars", () => {
  const ages = (counts: [number, number, number]) => (
    <AgeBars
      name="Open work by age"
      groups={["Under 7 days", "7 to 14 days", "Over 14 days"]}
      rows={[{ label: "Pull requests", counts }]}
    />
  );

  it("splits each row to scale and leaves out an empty part", () => {
    render(ages([3, 0, 1]));
    expect(
      screen.getAllByTestId("age-part").map((part) => part.style.width),
    ).toEqual(["75%", "25%"]);
    expect(cells("Open work by age")[1]).toEqual([
      "Pull requests",
      "3",
      "0",
      "1",
    ]);
  });

  it("has its own empty state", () => {
    render(ages([0, 0, 0]));
    expect(screen.getByText("Nothing is open")).toBeInTheDocument();
  });
});

describe("burn-up", () => {
  const weeks = [
    { label: "Dec 11", scope: 8, completed: 2 },
    { label: "Dec 18", scope: 10, completed: 4 },
  ];

  it("starts the forecast today and ends it on the scope line", () => {
    render(
      <BurnUp
        name="Burn-up"
        weeks={weeks}
        forecast={{ p50Weeks: 2, p80Weeks: 3 }}
      />,
    );
    // 2 past weeks and 3 ahead: today is the middle of the second of 5 slots.
    expect(screen.getByTestId("forecast-p50")).toHaveAttribute(
      "d",
      "M30 60 L70 0",
    );
    expect(screen.getByTestId("forecast-p80")).toHaveAttribute(
      "d",
      "M30 60 L90 0",
    );
    expect(cells("Burn-up")[3]).toEqual([
      "Forecast",
      "P50 in 2 weeks, P80 in 3 weeks",
      "",
    ]);
  });

  it("gives the reason when there is no forecast", () => {
    render(
      <BurnUp
        name="Burn-up"
        weeks={weeks}
        forecast={null}
        noForecast="Fewer than 6 weeks of history."
      />,
    );
    expect(screen.queryByTestId("forecast-range")).toBeNull();
    expect(
      screen.getAllByText("Fewer than 6 weeks of history.").length,
    ).toBeGreaterThan(0);
  });
});

describe("progress bar", () => {
  it("states the share and the marker in words", () => {
    render(
      <ProgressBar
        name="Milestone v1"
        done={14}
        total={20}
        marker={{ percent: 50, label: "Time gone" }}
      />,
    );
    expect(
      screen.getByRole("progressbar", { name: "Milestone v1" }),
    ).toHaveAttribute("aria-valuetext", "14 of 20 done (70%), Time gone: 50%");
    expect(screen.getByTestId("progress-fill").style.width).toBe("70%");
    expect(screen.getByTestId("progress-marker").style.left).toBe("50%");
  });

  it("has its own empty state", () => {
    render(<ProgressBar name="Milestone v1" done={0} total={0} />);
    expect(
      screen.getByText("No issues in this milestone yet"),
    ).toBeInTheDocument();
  });
});

describe("reading by touch", () => {
  const age = (
    <AgeBars
      name="Open work by age"
      groups={["Under 7 days", "7 to 14 days", "Over 14 days"]}
      rows={[{ label: "Pull requests", counts: [99, 0, 1] }]}
    />
  );
  const burn = (
    <BurnUp
      name="Burn-up"
      weeks={[{ label: "Dec 11", scope: 8, completed: 2 }]}
      forecast={null}
    />
  );

  it.each([
    ["Weekly work", bars],
    ["Burn-up", burn],
    ["Open work by age", age],
  ])("can show the numbers of %s on a phone", async (name, chart) => {
    const user = userEvent.setup();
    render(chart);
    const table = screen.getByRole("table", { name });
    const show = screen.getByRole("button", { name: "Show numbers" });
    expect(show).toHaveClass("min-h-10", "sm:hidden");
    expect(show).toHaveAttribute("aria-expanded", "false");
    expect(table.parentElement).toHaveClass("sr-only");
    await user.click(show);
    expect(show).toHaveAttribute("aria-expanded", "true");
    expect(show).toHaveTextContent("Hide numbers");
    expect(table.parentElement).not.toHaveClass("sr-only");
    // Wider screens have pointers that fit the marks: the table hides again.
    expect(table.parentElement).toHaveClass("sm:sr-only");
  });

  it("adds no button where every mark is large enough", () => {
    render(trend([10, 12]));
    expect(screen.queryByRole("button", { name: "Show numbers" })).toBeNull();
  });
});

describe("a value that is no number", () => {
  it("leaves the other weeks to scale and repeats no key", () => {
    const errors = vi.spyOn(console, "error");
    const { container } = render(
      <WeeklyBars
        name="Weekly work"
        weeks={weeks}
        series={[
          { name: "Pull requests", values: [4, 8, 2] },
          {
            name: "Issues",
            values: [undefined as unknown as number, NaN, 3],
          },
        ]}
      />,
    );
    const heights = screen.getAllByTestId("bar").map((b) => b.style.height);
    expect(heights).toEqual(["50%", "0%", "100%", "0%", "25%", "37.5%"]);
    // The ticks of an axis that ends at 8.
    expect(container).toHaveTextContent("840");
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
  });
});

it.each([undefined as unknown as number, NaN, Infinity, -Infinity])(
  "says no data in the table for %s",
  (value) => {
    render(
      <WeeklyBars
        name="Weekly work"
        weeks={["Dec 4"]}
        series={[
          { name: "Pull requests", values: [value] },
          { name: "Issues", values: [0] },
        ]}
      />,
    );
    expect(cells("Weekly work")[1]).toEqual(["Dec 4", "no data", "0"]);
  },
);
