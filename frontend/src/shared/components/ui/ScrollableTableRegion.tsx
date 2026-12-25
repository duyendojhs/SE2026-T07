"use client";

import { useEffect, useId, useRef, useState } from "react";

/** Scrollable table region that shows a subtle hint only when horizontal scroll is needed. */
export function ScrollableTableRegion({
  label,
  hint,
  framed = true,
  testId,
  children,
}: {
  label: string;
  hint: string;
  /** A border around the table, for one without cell padding of its own. */
  framed?: boolean;
  testId?: string;
  children: React.ReactNode;
}): React.JSX.Element {
  const regionRef = useRef<HTMLDivElement>(null);
  const hintId = useId();
  const [overflows, setOverflows] = useState(false);

  useEffect(() => {
    const element = regionRef.current;
    if (!element) return;

    const update = (): void => {
      setOverflows(element.scrollWidth > element.clientWidth);
    };
    update();

    window.addEventListener("resize", update);
    const observer =
      typeof ResizeObserver === "function" ? new ResizeObserver(update) : null;
    observer?.observe(element);

    return () => {
      window.removeEventListener("resize", update);
      observer?.disconnect();
    };
  }, []);

  return (
    <div className="my-4 space-y-2 [container-type:inline-size]">
      {overflows ? (
        <p id={hintId} className="muted text-xs">
          {hint}
        </p>
      ) : null}
      <div
        ref={regionRef}
        className={`overflow-x-auto ${framed ? "rounded-lg border border-[var(--border)]" : ""}`}
        data-testid={testId}
        tabIndex={0}
        role="region"
        aria-label={label}
        aria-describedby={overflows ? hintId : undefined}
      >
        {children}
      </div>
    </div>
  );
}
