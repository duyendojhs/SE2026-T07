"use client";

import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Figure, FILLS } from "./Figure";
import { Marks } from "./Marks";
import { percent, slotCentre } from "./scale";

export interface Bucket {
  label: string;
  count: number;
  /** Words for why this bucket stands out, such as a rule limit. */
  warning?: string;
}

/** Counts per size group, every column on the same scale. */
export function SizeHistogram({
  name,
  countName,
  buckets,
  unknown = 0,
}: {
  name: string;
  /** What a column counts, in the plural. */
  countName: string;
  buckets: Bucket[];
  /** Observations with no recorded size, left out of the columns. */
  unknown?: number;
}): React.JSX.Element {
  const sample = buckets.reduce((sum, bucket) => sum + bucket.count, 0);
  if (sample === 0) {
    return <EmptyState title={`No ${countName} with a recorded size yet`} />;
  }
  const max = Math.max(...buckets.map((bucket) => bucket.count));
  const slot = 100 / buckets.length;
  return (
    <Figure
      name={name}
      sample={sample}
      table={{
        columns: ["Size", countName, "Note"],
        rows: [
          ...buckets.map((b) => [b.label, b.count, b.warning ?? ""]),
          ...(unknown ? [["Size not recorded", unknown, ""]] : []),
        ],
      }}
    >
      {/* The top row is room for the number over the tallest column. */}
      <div className="relative mt-2 h-40 pt-5">
        <div aria-hidden="true" className="relative h-full">
          {buckets.map((bucket, i) => (
            <div
              key={bucket.label}
              className="absolute inset-y-0 px-1"
              style={{ left: `${i * slot}%`, width: `${slot}%` }}
            >
              <div className="relative h-full">
                <span
                  className="absolute inset-x-0 text-center text-xs font-semibold tabular-nums"
                  style={{ bottom: `${percent(bucket.count, max)}%` }}
                >
                  {bucket.count}
                </span>
                <span
                  data-testid="column"
                  className="absolute inset-x-0 bottom-0 rounded-t"
                  style={{
                    ...FILLS[bucket.warning ? "warning" : "solid"],
                    height: `${percent(bucket.count, max)}%`,
                  }}
                />
              </div>
            </div>
          ))}
        </div>
        <Marks
          name={`${name}, by size`}
          marks={buckets.map((bucket, i) => ({
            key: bucket.label,
            box: { left: `${i * slot}%`, width: `${slot}%`, height: "100%" },
            anchor: slotCentre(i, buckets.length),
            lines: [
              bucket.label,
              `${countName}: ${bucket.count}`,
              ...(bucket.warning ? [bucket.warning] : []),
            ],
          }))}
        />
      </div>
      <div aria-hidden="true" className="mt-1 flex text-xs">
        {buckets.map((bucket) => (
          <span
            key={bucket.label}
            className="min-w-0 flex-1 px-1 text-center break-words"
          >
            <span className="muted block">{bucket.label}</span>
            {bucket.warning ? (
              <span className="block text-[var(--warning-text)]">
                {bucket.warning}
              </span>
            ) : null}
          </span>
        ))}
      </div>
      {unknown ? (
        <p className="muted mt-2 text-xs">Size not recorded: {unknown}</p>
      ) : null}
    </Figure>
  );
}
