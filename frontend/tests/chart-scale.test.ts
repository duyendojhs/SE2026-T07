import { describe, expect, it } from "vitest";
import {
  areaPaths,
  axisMax,
  highest,
  labelledIndexes,
  linePaths,
  percent,
  plotPoints,
  slotCentre,
} from "@/shared/components/charts/scale";

describe("axisMax", () => {
  it.each([
    [0, 2],
    [1, 2],
    [2, 2],
    [3, 4],
    [7, 8],
    [16, 16],
    [17, 20],
    [29.5, 30],
    [61, 80],
    [210, 300],
  ])("ends the axis for %s at %s, with a whole middle tick", (value, max) => {
    expect(axisMax(value)).toBe(max);
    expect(Number.isInteger(axisMax(value) / 2)).toBe(true);
  });
});

describe("positions", () => {
  it("is true to scale and stays inside the plot", () => {
    expect(percent(5, 20)).toBe(25);
    expect(percent(0, 20)).toBe(0);
    expect(percent(25, 20)).toBe(100);
    expect(percent(-1, 20)).toBe(0);
    expect(percent(3, 0)).toBe(0);
  });

  it("centres one slot per week", () => {
    expect(slotCentre(0, 4)).toBe(12.5);
    expect(slotCentre(3, 4)).toBe(87.5);
  });

  it("keeps a week without a value as a gap, not a zero", () => {
    expect(plotPoints([10, null, 5], 10)).toEqual([
      { x: slotCentre(0, 3), y: 0 },
      null,
      { x: slotCentre(2, 3), y: 50 },
    ]);
  });
});

describe("paths", () => {
  const points = [
    { x: 10, y: 40 },
    { x: 30, y: 20 },
    null,
    { x: 70, y: 0 },
    null,
  ];

  it("breaks the line where a value is missing", () => {
    expect(linePaths(points)).toEqual(["M10 40 L30 20"]);
  });

  it("closes the area under each unbroken run only", () => {
    expect(areaPaths(points)).toEqual(["M10 100 L10 40 L30 20 L30 100 Z"]);
  });

  it("draws nothing for no points or a single one", () => {
    expect(linePaths([])).toEqual([]);
    expect(linePaths([{ x: 50, y: 50 }])).toEqual([]);
    expect(areaPaths([null, null])).toEqual([]);
  });
});

describe("labelledIndexes", () => {
  it("labels every week when there is room", () => {
    expect(labelledIndexes(8, 600)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
  });

  it("thins the labels on a phone and always keeps the latest week", () => {
    const shown = labelledIndexes(22, 240);
    expect(shown.at(-1)).toBe(21);
    expect(shown.length).toBeLessThanOrEqual(7);
    const gaps = shown.slice(1).map((value, i) => value - shown[i]);
    // Each label then has at least 34 px to itself.
    expect((Math.min(...gaps) * 240) / 22).toBeGreaterThanOrEqual(34);
  });

  it.each([
    [22, 240],
    [25, 240],
    [36, 240],
    [8, 240],
    [22, 500],
  ])("keeps %s slots' labels apart at %s px", (count, width) => {
    const size = 44;
    const shown = labelledIndexes(count, width, size);
    // Where each label starts and ends, leaning as the plot draws it.
    const boxes = shown.map((index) => {
      const x = ((index + 0.5) / count) * width;
      const outer = index === 0 || index === count - 1;
      const lean = outer && count * size > width ? x / width : 0.5;
      return [x - lean * size, x - lean * size + size];
    });
    boxes.slice(1).forEach(([left], i) => {
      expect(left).toBeGreaterThanOrEqual(boxes[i][1]);
    });
    expect(shown.at(-1)).toBe(count - 1);
  });

  it("labels all of a few weeks that fit, also on a phone", () => {
    expect(labelledIndexes(4, 222, 44)).toEqual([0, 1, 2, 3]);
  });

  it("has nothing to label without data", () => {
    expect(labelledIndexes(0, 320)).toEqual([]);
  });
});

describe("values that are no number", () => {
  it.each([NaN, Infinity, -Infinity, undefined as unknown as number])(
    "do not break the scale: %s",
    (value) => {
      expect(axisMax(value)).toBe(2);
      expect(percent(value, 10)).toBe(0);
      expect(percent(5, value)).toBe(0);
      expect(highest([4, value, 7])).toBe(7);
      expect(plotPoints([value], 10)).toEqual([null]);
    },
  );
});
