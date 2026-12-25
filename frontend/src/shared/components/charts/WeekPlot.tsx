"use client";

import { useEffect, useRef, useState } from "react";
import { formatNumber } from "@/shared/lib/format";
import { labelledIndexes, slotCentre } from "./scale";

/** The width of an element, so that axis labels can be thinned to fit. */
function useWidth(): [React.RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) =>
      setWidth(entry.contentRect.width),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/**
 * A plot with one value axis, from zero unless `min` says otherwise, and one
 * slot per week. Children are
 * placed in percentages of the plot.
 */
export function WeekPlot({
  labels,
  min = 0,
  max,
  unit = "",
  children,
}: {
  labels: string[];
  min?: number;
  max: number;
  unit?: string;
  children: React.ReactNode;
}): React.JSX.Element {
  const [ref, width] = useWidth();
  const last = labels.length - 1;
  // Only narrow slots make the outer labels leave the plot when centred.
  const narrow = labels.length * 44 > width;
  return (
    <div className="mt-2 grid grid-cols-[2.5rem_minmax(0,1fr)] gap-x-2 text-xs">
      <div
        aria-hidden="true"
        data-testid="week-axis"
        className="muted relative h-40 tabular-nums"
      >
        {[max, (min + max) / 2, min].map((tick, index) => (
          <span
            key={tick}
            className="absolute right-0 -translate-y-1/2"
            style={{ top: `${index * 50}%` }}
          >
            {formatNumber(tick)}
            {unit}
          </span>
        ))}
      </div>
      <div ref={ref} className="relative h-40">
        {[0, 50, 100].map((top) => (
          <span
            key={top}
            aria-hidden="true"
            className="absolute inset-x-0 h-px bg-[var(--chart-grid)]"
            style={{ top: `${top}%` }}
          />
        ))}
        {children}
      </div>
      <div aria-hidden="true" className="muted relative col-start-2 mt-1 h-4">
        {labelledIndexes(labels.length, width, 44).map((index) => {
          const x = slotCentre(index, labels.length);
          return (
            <span
              key={index}
              className="absolute whitespace-nowrap"
              style={{
                left: `${x}%`,
                // The outer labels lean inwards instead of leaving the plot.
                transform: `translateX(-${narrow && (index === 0 || index === last) ? x : 50}%)`,
              }}
            >
              {labels[index]}
            </span>
          );
        })}
      </div>
    </div>
  );
}
