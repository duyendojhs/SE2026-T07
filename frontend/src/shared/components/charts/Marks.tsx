"use client";

import { useEffect, useRef, useState } from "react";

export interface Mark {
  key: string;
  /** Where the mark is hit, inside the plot. */
  box: React.CSSProperties;
  /** Horizontal position of its tooltip, 0 to 100. */
  anchor: number;
  /** Tooltip lines; together they are also the mark's accessible name. */
  lines: string[];
}

const NEXT: Record<string, number> = {
  ArrowRight: 1,
  ArrowDown: 1,
  ArrowLeft: -1,
  ArrowUp: -1,
};

/**
 * The reading layer over a drawn plot: one tab stop, arrow keys move between
 * marks, and pointer, touch and focus show the same values. Escape closes.
 */
export function Marks({
  name,
  marks,
  band = false,
}: {
  name: string;
  marks: Mark[];
  /**
   * Shades the slot being read. The drawing must then come after this layer
   * and let the pointer through, so that the shade lies behind it.
   */
  band?: boolean;
}): React.JSX.Element {
  const [open, setOpen] = useState<number | null>(null);
  const [current, setCurrent] = useState(0);
  const ref = useRef<HTMLDivElement>(null);
  const stop = Math.min(current, marks.length - 1);
  const shown = open === null ? undefined : marks[open];

  useEffect(() => {
    if (open === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(null);
    };
    // A tap elsewhere closes it: touch browsers do not always move focus.
    const onDown = (event: Event) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(null);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown);
    };
  }, [open]);

  function move(event: React.KeyboardEvent, index: number): void {
    let next: number;
    if (event.key === "Home") next = 0;
    else if (event.key === "End") next = marks.length - 1;
    else if (event.key in NEXT) next = index + NEXT[event.key];
    else return;
    event.preventDefault();
    next = Math.min(marks.length - 1, Math.max(0, next));
    ref.current?.querySelectorAll("button")[next]?.focus();
  }

  return (
    <div ref={ref} role="group" aria-label={name} className="absolute inset-0">
      {marks.map((mark, index) => (
        <button
          key={mark.key}
          type="button"
          tabIndex={index === stop ? 0 : -1}
          aria-label={mark.lines.join(", ")}
          className={`absolute rounded-sm focus-visible:outline-offset-0 ${band && open === index ? "bg-[var(--surface-subtle)]" : ""}`}
          style={mark.box}
          onFocus={() => {
            setCurrent(index);
            setOpen(index);
          }}
          onBlur={() => setOpen(null)}
          onClick={() => setOpen(index)}
          onPointerEnter={() => setOpen(index)}
          onPointerLeave={(event) => {
            if (event.pointerType === "mouse") setOpen(null);
          }}
          onKeyDown={(event) => move(event, index)}
        />
      ))}
      {shown ? (
        // The focused mark already announces these lines.
        <div
          aria-hidden="true"
          data-testid="chart-tooltip"
          className="surface shell-border pointer-events-none absolute bottom-full z-10 mb-1 w-max max-w-[14rem] rounded-lg border px-3 py-2 text-xs shadow-md"
          style={{
            left: `${shown.anchor}%`,
            // Slides from left- to right-aligned, so it stays inside the plot.
            transform: `translateX(-${shown.anchor}%)`,
          }}
        >
          {shown.lines.map((line, index) => (
            <p key={index} className={index === 0 ? "font-semibold" : ""}>
              {line}
            </p>
          ))}
        </div>
      ) : null}
    </div>
  );
}
