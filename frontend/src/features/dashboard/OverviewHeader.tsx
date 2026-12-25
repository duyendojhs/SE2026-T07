"use client";

import { PanelRight } from "lucide-react";
import { SegmentedControl } from "@/shared/components/ui/SegmentedControl";
import { WINDOWS, type Weeks } from "@/shared/lib/useWeeks";

/** Where the repository card puts what it knows into the header. */
export interface HeaderSlots {
  pill: (element: HTMLElement | null) => void;
  sync: (element: HTMLElement | null) => void;
  result: (element: HTMLElement | null) => void;
}

export interface WindowControl {
  weeks: Weeks;
  onWeeks: (weeks: Weeks) => void;
  /** The window of the figures on screen, which can lag behind the choice. */
  shownWeeks: number | null;
  updating: boolean;
  contents: boolean;
  onContents: () => void;
}

export function OverviewHeader({
  slots,
  window,
}: {
  slots?: HeaderSlots;
  window?: WindowControl;
}): React.JSX.Element {
  return (
    <div className="mb-6">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h1 className="text-2xl font-bold tracking-tight">Overview</h1>
        <div ref={slots?.pill} className="min-w-0" />
        <div ref={slots?.sync} className="sm:ml-auto" />
      </div>
      <div ref={slots?.result} />
      {window ? (
        <div className="shell-border mt-3 flex flex-wrap items-center justify-between gap-3 border-b pb-4">
          <SegmentedControl
            label="Time window"
            options={WINDOWS.map((value) => ({
              value: String(value),
              label: `${value}w`,
            }))}
            value={String(window.weeks)}
            onChange={(value) => window.onWeeks(Number(value) as Weeks)}
          />
          <div className="ml-auto flex items-center gap-3 text-sm">
            <p role="status" className="muted">
              {window.updating ? "Updating…" : ""}
            </p>
            {window.shownWeeks !== null ? (
              <p className="muted">Last {window.shownWeeks} weeks</p>
            ) : null}
            <button
              type="button"
              aria-label="Contents list"
              aria-pressed={window.contents}
              onClick={window.onContents}
              className="hidden size-9 items-center justify-center rounded-lg border border-[var(--control-border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] aria-pressed:text-[var(--primary)] xl:flex"
            >
              <PanelRight aria-hidden="true" size={18} />
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
