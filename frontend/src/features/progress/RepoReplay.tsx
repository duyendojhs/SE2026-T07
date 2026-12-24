"use client";

import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useApi } from "@/shared/api/useApi";
import type { ProgressPayload } from "@/shared/api/types";
import { Panel } from "@/shared/components/ui/Panel";
import { buildRepoReplay, REPLAY_WEEKS, replayBoundary } from "./replay";

const dateFormatter = new Intl.DateTimeFormat("en-US", {
  timeZone: "UTC",
  month: "short",
  day: "numeric",
  year: "numeric",
});
const dateLabel = (value: string) => dateFormatter.format(new Date(value));
const LAST_WEEK = REPLAY_WEEKS - 1;

export function RepoReplay({
  slug,
  current,
}: {
  slug: string;
  current: ProgressPayload;
}): React.JSX.Element {
  const [expanded, setExpanded] = useState(false);
  const [opened, setOpened] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(LAST_WEEK);
  const [previousCurrent, setPreviousCurrent] = useState(current);
  const contentId = useId();
  const headingId = useId();
  const closureNoteId = useId();
  const radios = useRef<Array<HTMLButtonElement | null>>([]);
  const boundary = replayBoundary(current);
  const historyPath =
    opened && boundary
      ? `/api/v1/tenants/${slug}/progress?as_of=${encodeURIComponent(boundary)}`
      : null;
  const historical = useApi<ProgressPayload>(historyPath);
  const replay = historical.data
    ? buildRepoReplay(historical.data, current)
    : null;
  const selected = replay?.weeks[selectedIndex];
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const pendingRetryFocusRef = useRef(false);
  useEffect(() => {
    if (!pendingRetryFocusRef.current || historical.loading) return;
    pendingRetryFocusRef.current = false;
    // Only when focus was lost with the Retry history button.
    if (document.activeElement !== document.body) return;
    (retryButtonRef.current ?? radios.current[selectedIndex])?.focus();
  }, [historical.loading, selectedIndex]);
  const move = (index: number) => {
    const target = (index + REPLAY_WEEKS) % REPLAY_WEEKS;
    setSelectedIndex(target);
    radios.current[target]?.focus();
  };

  if (current !== previousCurrent) {
    setPreviousCurrent(current);
    setExpanded(false);
    setOpened(false);
    setSelectedIndex(LAST_WEEK);
  }

  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">
            <button
              type="button"
              aria-expanded={expanded}
              aria-controls={contentId}
              onClick={() => {
                setOpened(true);
                setExpanded((value) => !value);
              }}
              className="flex min-h-11 items-center gap-2 rounded text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]"
            >
              Repo Replay
              <ChevronDown
                aria-hidden="true"
                className={expanded ? "h-4 w-4 rotate-180" : "h-4 w-4"}
              />
            </button>
          </h2>
          <p className="muted mt-2 max-w-2xl text-sm">
            Explore eight weeks of team activity from Progress metadata. This
            view never reads source code, diffs, or patches.
          </p>
        </div>
        <span className="rounded-full bg-[var(--primary-soft)] px-3 py-1 text-xs font-semibold text-[var(--primary)]">
          Metadata only
        </span>
      </div>

      <div id={contentId} hidden={!expanded} className="mt-5">
        {opened ? (
          <>
            {historical.loading ? (
              <p className="muted" role="status">
                Loading earlier weeks…
              </p>
            ) : !boundary ? (
              <p role="status">
                The current Progress window is invalid, so Replay is
                unavailable.
              </p>
            ) : !replay ? (
              <div className="rounded-lg border border-amber-400 p-4">
                {historical.error ? (
                  <p role="alert">
                    Could not load earlier weeks. The eight-week replay is
                    unavailable.
                  </p>
                ) : (
                  <p role="status">
                    Earlier weeks are incomplete or invalid. The eight-week
                    replay is unavailable.
                  </p>
                )}
                <button
                  ref={retryButtonRef}
                  type="button"
                  onClick={() => {
                    pendingRetryFocusRef.current = true;
                    historical.reload();
                  }}
                  className="mt-3 rounded-lg border border-[var(--border)] px-3 py-2 font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]"
                >
                  Retry history
                </button>
              </div>
            ) : replay && selected ? (
              <>
                <div
                  role="radiogroup"
                  aria-label="Select a Replay week"
                  className="grid grid-cols-2 gap-2 sm:grid-cols-4"
                  onKeyDown={(event) => {
                    const index = selectedIndex;
                    const target =
                      event.key === "ArrowRight" || event.key === "ArrowDown"
                        ? index + 1
                        : event.key === "ArrowLeft" || event.key === "ArrowUp"
                          ? index - 1
                          : event.key === "Home"
                            ? 0
                            : event.key === "End"
                              ? LAST_WEEK
                              : index;
                    if (target !== index) {
                      event.preventDefault();
                      move(target);
                    }
                  }}
                >
                  {replay.weeks.map((week, index) => (
                    <button
                      key={week.weekStart}
                      ref={(element) => {
                        radios.current[index] = element;
                      }}
                      type="button"
                      role="radio"
                      aria-checked={selectedIndex === index}
                      tabIndex={selectedIndex === index ? 0 : -1}
                      onClick={() => setSelectedIndex(index)}
                      className={`min-w-0 rounded-lg border px-3 py-2 text-left text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] ${selectedIndex === index ? "border-[var(--primary)] bg-[var(--primary-soft)] font-semibold" : "border-[var(--border)]"}`}
                    >
                      <span className="block text-xs">Week {index + 1}</span>
                      <time dateTime={week.weekStart} className="mt-1 block">
                        {dateLabel(week.weekStart)}
                      </time>
                      <span
                        aria-hidden="true"
                        className={`mt-1 block text-xs ${selectedIndex === index ? "" : "invisible"}`}
                      >
                        Selected
                      </span>
                    </button>
                  ))}
                </div>

                <section aria-labelledby={headingId} className="mt-5">
                  <h3 id={headingId} className="text-lg font-semibold">
                    Selected week: {dateLabel(selected.weekStart)} –{" "}
                    {dateLabel(selected.weekEnd)}
                  </h3>
                  <dl className="mt-3 grid grid-cols-1 gap-x-5 gap-y-3 sm:grid-cols-3">
                    <div>
                      <dt className="muted text-sm">Issues opened</dt>
                      <dd className="text-2xl font-semibold tabular-nums">
                        {selected.issuesOpened}
                      </dd>
                    </div>
                    <div>
                      <dt className="muted text-sm">
                        Issues by latest recorded closure
                      </dt>
                      <dd
                        aria-describedby={closureNoteId}
                        className="text-2xl font-semibold tabular-nums"
                      >
                        {selected.issuesClosed}
                      </dd>
                    </div>
                    <div>
                      <dt className="muted text-sm">PRs merged</dt>
                      <dd className="text-2xl font-semibold tabular-nums">
                        {selected.prsMerged}
                      </dd>
                    </div>
                  </dl>
                  <p
                    id={closureNoteId}
                    className="muted mt-3 max-w-2xl text-xs"
                  >
                    Counts use each issue’s currently stored closure date.
                    Reopening an issue removes its earlier closure from this
                    view. Closing it again counts only the latest closure.
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      aria-disabled={selectedIndex === 0}
                      onClick={() =>
                        setSelectedIndex((index) => Math.max(0, index - 1))
                      }
                      className="rounded-lg border border-[var(--border)] px-3 py-2 font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
                    >
                      Previous week
                    </button>
                    <p className="muted text-sm" role="status">
                      Week {selectedIndex + 1} of {REPLAY_WEEKS}
                    </p>
                    <button
                      type="button"
                      aria-disabled={selectedIndex === LAST_WEEK}
                      onClick={() =>
                        setSelectedIndex((index) =>
                          Math.min(LAST_WEEK, index + 1),
                        )
                      }
                      className="rounded-lg border border-[var(--border)] px-3 py-2 font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
                    >
                      Next week
                    </button>
                  </div>
                </section>
              </>
            ) : null}
            <p className="muted mt-4 text-xs">
              Counts are team-level metadata from the existing Progress API.
              Historical and current windows are independent reads.
            </p>
          </>
        ) : null}
      </div>
    </Panel>
  );
}
