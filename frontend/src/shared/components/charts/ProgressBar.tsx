"use client";

import { Marks } from "./Marks";
import { percent } from "./scale";

/**
 * A share of a whole, with an optional marker such as the time already gone.
 * A single value needs no table: the bar's own text and values carry it.
 */
export function ProgressBar({
  name,
  done,
  total,
  marker,
}: {
  name: string;
  done: number;
  total: number;
  marker?: { percent: number; label: string } | null;
}): React.JSX.Element {
  if (total <= 0) {
    return <p className="muted text-xs">No issues in this milestone yet</p>;
  }
  const share = percent(done, total);
  const text = `${done} of ${total} done (${Math.round(share)}%)`;
  const markerText = marker
    ? `${marker.label}: ${Math.round(marker.percent)}%`
    : null;
  return (
    <div className="relative h-6 min-w-24">
      <div
        role="progressbar"
        aria-label={name}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={done}
        aria-valuetext={markerText ? `${text}, ${markerText}` : text}
        className="absolute inset-x-0 top-2 h-2 rounded bg-[var(--surface-subtle)]"
      >
        <span
          data-testid="progress-fill"
          className={`block h-full rounded ${done >= total ? "bg-[var(--success)]" : "bg-[var(--chart-1)]"}`}
          style={{ width: `${share}%` }}
        />
      </div>
      {marker ? (
        <span
          aria-hidden="true"
          data-testid="progress-marker"
          className="absolute inset-y-0 -translate-x-1/2 border-l-2 border-dotted border-[var(--foreground)]"
          style={{ left: `${percent(marker.percent, 100)}%` }}
        />
      ) : null}
      <Marks
        name={`${name}, values`}
        marks={[
          {
            key: name,
            box: { left: 0, width: "100%", height: "100%" },
            anchor: share,
            lines: [name, text, ...(markerText ? [markerText] : [])],
          },
        ]}
      />
    </div>
  );
}
