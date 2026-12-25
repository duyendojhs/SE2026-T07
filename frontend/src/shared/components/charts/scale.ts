/**
 * Geometry of the charts. Positions are percentages of the plot, x from the
 * left and y from the top, so a plot needs no measured size to be true to scale.
 */

export interface Point {
  x: number;
  y: number;
}

const STEPS = [1, 1.5, 2, 3, 4, 5, 6, 8, 10];

/** The largest of the values that are numbers, or 0. */
export function highest(values: ReadonlyArray<number>): number {
  return Math.max(0, ...values.filter(Number.isFinite));
}

/** A round end for an axis from zero; half of it is a whole number. */
export function axisMax(value: number): number {
  if (!Number.isFinite(value)) return 2;
  const half = Math.max(value / 2, 1);
  const unit = 10 ** Math.floor(Math.log10(half));
  const step = STEPS.map((s) => s * unit).find(
    (s) => s >= half && Number.isInteger(s),
  )!;
  return 2 * step;
}

/** How far along the axis a value is, from 0 to 100. */
export function percent(value: number, max: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(max) || max <= 0) return 0;
  return Math.min(100, Math.max(0, (value / max) * 100));
}

/** The middle of one of `count` equal slots across the plot. */
export function slotCentre(index: number, count: number): number {
  return ((index + 0.5) / count) * 100;
}

/** One point per slot; a missing value stays missing. */
export function plotPoints(
  values: ReadonlyArray<number | null>,
  max: number,
): Array<Point | null> {
  return values.map((value, index) =>
    value === null || !Number.isFinite(value)
      ? null
      : { x: slotCentre(index, values.length), y: 100 - percent(value, max) },
  );
}

function runs(points: ReadonlyArray<Point | null>): Point[][] {
  const all: Point[][] = [[]];
  for (const point of points) {
    if (point) all[all.length - 1].push(point);
    else all.push([]);
  }
  // A single point has no line; the chart marks it with its dot.
  return all.filter((run) => run.length > 1);
}

const trace = (run: Point[]): string =>
  run.map(({ x, y }) => `${x} ${y}`).join(" L");

export function linePaths(points: ReadonlyArray<Point | null>): string[] {
  return runs(points).map((run) => `M${trace(run)}`);
}

export function areaPaths(points: ReadonlyArray<Point | null>): string[] {
  return runs(points).map(
    (run) => `M${run[0].x} 100 L${trace(run)} L${run[run.length - 1].x} 100 Z`,
  );
}

/**
 * Which slots get an axis label. Narrow plots show fewer labels, never fewer
 * data points; the latest slot is always labelled.
 */
export function labelledIndexes(
  count: number,
  width: number,
  labelWidth = 34,
): number[] {
  const step = Math.max(
    1,
    Math.ceil((count * labelWidth) / Math.max(width, 1)),
  );
  // A slot as wide as its label needs no thinning and no leaning.
  if (step === 1) {
    return Array.from({ length: count }, (_, index) => index);
  }
  const last = count - 1;
  // The outer labels lean inwards, so they need half a label more room.
  const room = (gap: number): boolean =>
    (gap * width) / count >= labelWidth * 1.5;
  return Array.from({ length: count }, (_, index) => index).filter(
    (index) =>
      (last - index) % step === 0 &&
      (index === last || (room(last - index) && (index !== 0 || room(step)))),
  );
}
