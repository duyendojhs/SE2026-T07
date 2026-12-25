import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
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

    await user.tab();
    expect(document.body).toHaveFocus();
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
    expect(screen.getByText("Small sample")).toBeInTheDocument();
    expect(screen.queryByTestId("trend-line")).toBeNull();
    unmount();
    render(trend([10, 12], 3));
    expect(screen.queryByText("Small sample")).toBeNull();
  });

  it("has its own empty state when no week has a value", () => {
    render(trend([null, null]));
    expect(screen.getByText("No median wait to show yet")).toBeInTheDocument();
  });
});
