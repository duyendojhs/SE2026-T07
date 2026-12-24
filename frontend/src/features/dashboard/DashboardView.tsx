"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { apiUrl } from "@/shared/api/http";
import { useApi } from "@/shared/api/useApi";
import type {
  DashboardPayload,
  Finding,
  MetricKpi,
  SyncRepoResult,
} from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import {
  findingSubject,
  formatKpiValue,
  isWeakSignal,
  metaBoolean,
  metaNumber,
  metaString,
} from "@/shared/lib/format";

const KPI_ORDER: Array<{ key: keyof DashboardPayload["kpis"]; label: string }> =
  [
    { key: "prs_awaiting_review", label: "PRs awaiting review" },
    { key: "stale_issue_count", label: "Stale issues" },
    { key: "milestone_completion", label: "Milestone completion" },
    { key: "review_concentration_hhi", label: "Review concentration (HHI)" },
  ];

const timestamp = (value: string): string =>
  new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  }).format(new Date(value));

// What the backend computes: app/metrics/service.py and snapshot.py.
function kpiHelp(metric: MetricKpi): string | null {
  switch (metric.key) {
    case "prs_awaiting_review":
      return "Open, non-draft pull requests that no person has reviewed yet. n counts all pull requests on record.";
    case "stale_issue_count": {
      const days = metaNumber(metric, "stale_after_days");
      const span =
        days === null
          ? "no recent comment"
          : `no comment for ${days} days or more`;
      return `Open issues with ${span}, counting from when they were opened. n counts all issues on record.`;
    }
    case "milestone_completion": {
      const name = metaString(metric, "milestone");
      return `Closed issues out of all issues in ${name ? `the milestone ${name}` : "the milestone"}. n counts the issues in it.`;
    }
    case "review_concentration_hhi":
      return "1 means one person did every review; the lower the value, the more evenly reviews are shared. n counts reviews by people.";
    default:
      return null;
  }
}

function WeakSignalBadge({ metric }: { metric: MetricKpi }): React.JSX.Element {
  return (
    <p className="mt-2 text-xs">
      <span className="rounded bg-amber-100 px-2 py-1 font-semibold text-amber-900">
        Weak signal
      </span>{" "}
      <span className="muted">n = {metric.n}</span>
    </p>
  );
}

function KpiCard({
  label,
  metric,
}: {
  label: string;
  metric: MetricKpi;
}): React.JSX.Element {
  const milestone = metric.key === "milestone_completion";
  const labelMeta = milestone ? metaString(metric, "label") : null;
  const percentMeta = milestone ? metaNumber(metric, "percent") : null;
  const hiddenByMeta =
    milestone &&
    (metaBoolean(metric, "hidden") === true ||
      metric.value === null ||
      labelMeta === "0/0 issues");
  const display =
    hiddenByMeta || metric.value === null
      ? "Data unavailable"
      : percentMeta !== null && metric.unit === "percent"
        ? `${percentMeta.toFixed(1)}%`
        : formatKpiValue(metric);
  return (
    <Panel>
      <p className="muted text-sm">{label}</p>
      <p className="mt-2 text-3xl font-bold" data-testid={`kpi-${metric.key}`}>
        {display}
      </p>
      {milestone && labelMeta && !hiddenByMeta ? (
        <p className="muted mt-1 text-sm">{labelMeta}</p>
      ) : null}
      {isWeakSignal(metric) ? (
        <WeakSignalBadge metric={metric} />
      ) : (
        <p className="muted mt-2 text-xs">n = {metric.n}</p>
      )}
      <p className="muted mt-2 text-xs [overflow-wrap:anywhere]">
        {kpiHelp(metric)}
      </p>
    </Panel>
  );
}

function FindingRow({ finding }: { finding: Finding }): React.JSX.Element {
  const action = finding.action?.trim();
  const subject = findingSubject(finding.evidence);
  return (
    <li className="border-t border-[var(--border)] py-3 first:border-t-0">
      <Link
        className="block w-fit max-w-full break-words text-[var(--primary)] underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]"
        href={`/findings/${finding.id}`}
      >
        {action ? <span className="block font-semibold">{action}</span> : null}
        <span className={`block ${action ? "text-sm" : "font-semibold"}`}>
          {finding.title}
        </span>
        {subject ? (
          <span className="block text-sm [overflow-wrap:anywhere]">
            {subject}
          </span>
        ) : null}
      </Link>
      {!action ? (
        <p className="muted mt-1 text-sm">No recommended action available.</p>
      ) : null}
      <p className="muted mt-1 break-words text-sm [overflow-wrap:anywhere]">
        {finding.severity} · {finding.status} · {finding.rule_id}@v
        {finding.rule_version}
      </p>
    </li>
  );
}

interface RepositorySync {
  id: string;
  full_name: string;
  sync_status: string;
  last_synced_at: string | null;
}

interface RepoSyncFeedback {
  kind: "success" | "warning" | "error";
  message: string;
}

const FEEDBACK_COLORS: Record<RepoSyncFeedback["kind"], string> = {
  success: "text-emerald-700",
  warning: "text-amber-800",
  error: "text-red-700",
};

const COUNT_NAMES: Record<string, string> = {
  pull_requests: "pull requests",
  pr_files: "pull request files",
  pr_commits_linked: "pull request commits",
};

// Keyed by the prefix of an entry in the sync `errors` list. A failed issues or
// pull request step also skips everything fetched per item.
const SYNC_GAPS: Record<string, string> = {
  issues: "issues and their comments",
  issue: "some issue titles",
  pull_requests:
    "pull requests with their files, reviews, comments and commits",
  pr_files: "files of some pull requests",
  "comments/reviews": "comments and reviews of some items",
  commits: "commits",
  pr_commits: "commits of some pull requests",
};

const UNKNOWN_RESULT: RepoSyncFeedback = {
  kind: "warning",
  message:
    "The sync result is unknown: the server did not confirm a result. The sync may still be running, so check the repository status before syncing again.",
};

// The auth callbacks redirect here with one of these parameters.
const CALLBACK_NOTICES = [
  ["installed", "GitHub App installation connected."],
  ["connected", "Signed in with GitHub."],
] as const;

function readCallbackNotice(): string | null {
  const params = new URLSearchParams(window.location.search);
  const match = CALLBACK_NOTICES.find(([name]) => params.get(name) === "1");
  return match ? match[1] : null;
}

// Only rendered on the client, inside RequireTenant.
function CallbackNotice(): React.JSX.Element | null {
  const [notice] = useState(readCallbackNotice);
  useEffect(() => {
    if (!notice) return;
    // Removed from the address so that reload and Back do not repeat it.
    const url = new URL(window.location.href);
    for (const [name] of CALLBACK_NOTICES) url.searchParams.delete(name);
    window.history.replaceState(null, "", url);
  }, [notice]);
  return notice ? (
    <p role="status" className="mb-4 text-sm text-emerald-700">
      {notice}
    </p>
  ) : null;
}

function formatSyncCounts(counts: Record<string, number>): string {
  const entries = Object.entries(counts);
  if (entries.length === 0) return "no records updated";
  return entries
    .map(([key, value]) => `${value} ${COUNT_NAMES[key] ?? key}`)
    .join(", ");
}

// Counts are only shown for a complete sync: after a failure they can include
// rows that were rolled back.
function describeSync(result: SyncRepoResult): RepoSyncFeedback {
  if (result.status === "ready") {
    return {
      kind: "success",
      message: `Synced (${result.backfill_days}-day backfill): ${formatSyncCounts(result.counts)}.`,
    };
  }
  if (result.status !== "partial" && result.status !== "error") {
    return {
      kind: "warning",
      message:
        "The sync returned an unrecognised result. Check the repository status.",
    };
  }
  const gaps = new Set<string>();
  let rulesFailed = false;
  for (const entry of result.errors) {
    const prefix = entry.split(":")[0].replace(/ \d+$/, "");
    if (prefix === "rules") rulesFailed = true;
    else gaps.add(SYNC_GAPS[prefix] ?? "other data");
  }
  const failed = result.status === "error";
  const parts = [failed ? "Sync failed." : "Sync incomplete."];
  if (gaps.size > 0) {
    const label = failed ? "Not synced" : "Not fully synced";
    parts.push(`${label}: ${[...gaps].join("; ")}.`);
  }
  if (rulesFailed) parts.push("Findings were not updated.");
  return { kind: failed ? "error" : "warning", message: parts.join(" ") };
}

// useApi drops its data while it reloads. This page keeps the last answer, so a
// reload does not replace what the reader is looking at.
function useKeptApi<T>(path: string) {
  const { data, error, loading, reload } = useApi<T>(path);
  const [lastData, setLastData] = useState<T | null>(null);
  const [lastError, setLastError] = useState<string | null>(null);
  if (data !== null && data !== lastData) setLastData(data);
  if (!loading && error !== lastError) setLastError(error);
  const shown = data ?? lastData;
  return {
    data: shown,
    error: loading ? lastError : error,
    loading: loading && shown === null,
    reloading: loading,
    reload,
  };
}

function SyncFeedback({
  feedback,
  pageFailed,
}: {
  feedback: RepoSyncFeedback;
  /** A failure panel above can push the result out of view. */
  pageFailed: boolean;
}): React.JSX.Element {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [feedback]);
  useEffect(() => {
    if (pageFailed) ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [pageFailed]);
  return (
    <p
      ref={ref}
      role={feedback.kind === "error" ? "alert" : "status"}
      className={`mt-2 break-words text-sm [overflow-wrap:anywhere] ${FEEDBACK_COLORS[feedback.kind]}`}
    >
      {feedback.message}
    </p>
  );
}

// The alert is removed while a retry runs, so the same failure is announced
// again when it comes back.
function LoadFailure({
  message,
  retrying,
  label,
  buttonRef,
  onRetry,
}: {
  message: string;
  retrying: boolean;
  label: string;
  buttonRef: React.RefObject<HTMLButtonElement>;
  onRetry: () => void;
}): React.JSX.Element {
  return (
    <>
      <p role="status" className="muted">
        {retrying ? "Retrying…" : ""}
      </p>
      {retrying ? null : (
        <p role="alert" className="break-words [overflow-wrap:anywhere]">
          {message}
        </p>
      )}
      <button
        ref={buttonRef}
        type="button"
        aria-disabled={retrying}
        onClick={retrying ? undefined : onRetry}
        className="mt-3 rounded border border-[#7c8aa0] px-4 py-2 aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
      >
        {label}
      </button>
    </>
  );
}

function RepositorySyncStatus({
  slug,
  role,
  feedbackByRepo,
  onFeedback,
  onSynced,
  pageFailed,
}: {
  slug: string;
  role: string | null;
  feedbackByRepo: Record<string, RepoSyncFeedback>;
  onFeedback: (repoId: string, feedback: RepoSyncFeedback | null) => void;
  onSynced: () => void;
  pageFailed: boolean;
}): React.JSX.Element {
  const canSync = role === "owner" || role === "member";
  const { data, error, loading, reloading, reload } = useKeptApi<
    RepositorySync[]
  >(`/api/v1/tenants/${slug}/repos`);
  const [syncingRepoIds, setSyncingRepoIds] = useState<ReadonlySet<string>>(
    new Set(),
  );
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingRetryFocusRef = useRef(false);

  useEffect(() => {
    pendingRetryFocusRef.current = false;
  }, [slug]);

  useEffect(() => {
    if (!pendingRetryFocusRef.current || reloading) return;
    pendingRetryFocusRef.current = false;
    if (error) {
      retryButtonRef.current?.focus();
    } else {
      headingRef.current?.focus();
    }
  }, [error, reloading]);

  function handleRetry(): void {
    pendingRetryFocusRef.current = true;
    reload();
  }

  async function handleSync(repoId: string): Promise<void> {
    if (syncingRepoIds.has(repoId)) return;
    setSyncingRepoIds((current) => new Set(current).add(repoId));
    onFeedback(repoId, null);
    try {
      const response = await fetch(
        apiUrl(`/api/v1/tenants/${slug}/repos/${repoId}/sync`),
        {
          method: "POST",
          credentials: "include",
        },
      );
      if (response.ok) {
        const result = (await response.json()) as SyncRepoResult;
        onFeedback(repoId, describeSync(result));
        reload();
        onSynced();
        return;
      }
      let detail = "";
      try {
        const body = (await response.json()) as { detail?: unknown };
        if (typeof body.detail === "string") detail = body.detail;
      } catch {
        detail = "";
      }
      // A gateway timeout can arrive after the sync request reached the app,
      // even when the response includes a detail, so its outcome is unknown.
      // Other detail-less 5xx responses may also come from a proxy or crash.
      if (response.status === 504 || (response.status >= 500 && !detail)) {
        onFeedback(repoId, UNKNOWN_RESULT);
        reload();
        return;
      }
      let message: string;
      if (response.status === 409) {
        message = "Sync is already in progress for this repository.";
        reload();
      } else if (response.status === 429) {
        const retryAfter = response.headers?.get?.("Retry-After");
        message = retryAfter
          ? `Sync cooldown active. Try again in ${retryAfter}s.`
          : "Sync cooldown active. Please try again later.";
      } else {
        message = detail || `Sync failed with status ${response.status}.`;
      }
      onFeedback(repoId, { kind: "error", message });
    } catch {
      onFeedback(repoId, UNKNOWN_RESULT);
      reload();
    } finally {
      setSyncingRepoIds((current) => {
        const next = new Set(current);
        next.delete(repoId);
        return next;
      });
    }
  }

  const failure = error ? (
    <div className="mt-3">
      <LoadFailure
        message={
          data ? `Repository status could not be refreshed. ${error}` : error
        }
        retrying={reloading}
        label="Retry repository sync"
        buttonRef={retryButtonRef}
        onRetry={handleRetry}
      />
    </div>
  ) : null;

  return (
    <Panel>
      <h2 ref={headingRef} tabIndex={-1} className="text-xl font-semibold">
        Repository sync status
      </h2>
      {loading ? (
        <p role="status" className="muted mt-3">
          Loading repository sync…
        </p>
      ) : !data ? (
        (failure ?? (
          <p className="muted mt-3">Repository sync data unavailable.</p>
        ))
      ) : data.length === 0 ? (
        <>
          {failure}
          <p className="muted mt-3">No repositories connected.</p>
          <p className="mt-2 text-sm">
            To connect one,{" "}
            <Link className="text-[var(--primary)] underline" href="/install">
              install the GitHub App
            </Link>
            .
          </p>
        </>
      ) : (
        <>
          {failure}
          <ul className="mt-3">
            {data.map((repo) => {
              const feedback = feedbackByRepo[repo.id];
              const isSyncing = syncingRepoIds.has(repo.id);
              return (
                <li
                  key={repo.id}
                  className="border-t border-[var(--border)] py-3 first:border-t-0"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="break-all font-semibold">
                        {repo.full_name}
                      </p>
                      <p className="muted break-words text-sm [overflow-wrap:anywhere]">
                        Status: {repo.sync_status}
                      </p>
                      <p className="muted text-sm">
                        Last synced:{" "}
                        {repo.last_synced_at ? (
                          <time dateTime={repo.last_synced_at}>
                            {timestamp(repo.last_synced_at)}
                          </time>
                        ) : (
                          "No recorded sync"
                        )}
                      </p>
                    </div>
                    {canSync ? (
                      <button
                        type="button"
                        // Not `disabled`: that would drop keyboard focus.
                        aria-disabled={isSyncing}
                        onClick={() => void handleSync(repo.id)}
                        className="rounded border border-[#7c8aa0] px-3 py-1.5 text-sm font-medium aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
                      >
                        {isSyncing ? "Syncing…" : "Sync now"}
                      </button>
                    ) : null}
                  </div>
                  {feedback ? (
                    <SyncFeedback feedback={feedback} pageFailed={pageFailed} />
                  ) : null}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Panel>
  );
}

function DashboardContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const { data, error, loading, reloading, reload } =
    useKeptApi<DashboardPayload>(`/api/v1/tenants/${slug}/dashboard`);
  const [feedbackByRepo, setFeedbackByRepo] = useState<
    Record<string, RepoSyncFeedback>
  >({});

  function handleSyncFeedback(
    repoId: string,
    feedback: RepoSyncFeedback | null,
  ): void {
    setFeedbackByRepo((prev) => {
      if (feedback === null) {
        const next = { ...prev };
        delete next[repoId];
        return next;
      }
      return { ...prev, [repoId]: feedback };
    });
  }
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const noDataRef = useRef<HTMLParagraphElement>(null);
  const pendingRetryFocusRef = useRef(false);

  useEffect(() => {
    pendingRetryFocusRef.current = false;
  }, [slug]);

  useEffect(() => {
    if (!pendingRetryFocusRef.current || reloading) return;
    pendingRetryFocusRef.current = false;
    if (error) {
      retryButtonRef.current?.focus();
    } else if (data) {
      contentRef.current?.focus();
    } else {
      noDataRef.current?.focus();
    }
  }, [data, error, reloading]);

  function handleRetry(): void {
    pendingRetryFocusRef.current = true;
    reload();
  }

  if (loading) return <p role="status">Loading dashboard…</p>;
  const failure = error ? (
    <Panel>
      <LoadFailure
        message={
          data ? `The numbers below could not be refreshed. ${error}` : error
        }
        retrying={reloading}
        label="Retry"
        buttonRef={retryButtonRef}
        onRetry={handleRetry}
      />
    </Panel>
  ) : null;
  if (!data) {
    return (
      failure ?? (
        <Panel>
          <p ref={noDataRef} tabIndex={-1}>
            No dashboard data.
          </p>
        </Panel>
      )
    );
  }

  const milestoneKpi = data.kpis.milestone_completion;
  const milestoneHidden =
    !data.has_milestones || metaBoolean(milestoneKpi, "hidden") === true;
  return (
    <div ref={contentRef} tabIndex={-1} className="space-y-8 rounded">
      {failure}
      <div className="grid gap-4 sm:grid-cols-2">
        {KPI_ORDER.map(({ key, label }) => {
          const metric = data.kpis[key];
          if (key === "milestone_completion" && milestoneHidden) {
            return (
              <div key={key} className="min-w-0">
                <Panel>
                  <p className="muted text-sm">{label}</p>
                  <p className="mt-2 text-lg font-semibold">
                    No milestones found
                  </p>
                  <p className="muted mt-2 break-words text-sm [overflow-wrap:anywhere]">
                    {data.milestone_fallback?.reason ??
                      "No milestones found; showing weekly throughput instead."}
                  </p>
                  {data.milestone_fallback ? (
                    <>
                      <p className="mt-2 text-sm">
                        Throughput:{" "}
                        <strong>
                          {formatKpiValue(data.milestone_fallback.metric)}{" "}
                          {data.milestone_fallback.metric.unit}
                        </strong>
                      </p>
                      <p className="muted mt-2 text-xs">
                        Pull requests merged in the last 7 days.
                      </p>
                    </>
                  ) : null}
                </Panel>
              </div>
            );
          }
          return (
            <div key={key} className="min-w-0">
              <KpiCard label={label} metric={metric} />
            </div>
          );
        })}
      </div>

      <RepositorySyncStatus
        key={slug}
        slug={slug}
        role={role}
        feedbackByRepo={feedbackByRepo}
        onFeedback={handleSyncFeedback}
        onSynced={reload}
        pageFailed={error !== null}
      />

      <Panel>
        <h2 className="text-xl font-semibold">Recommended actions</h2>
        {data.top_findings.length === 0 ? (
          <p className="muted mt-3">No open findings right now.</p>
        ) : (
          <ul className="mt-3">
            {data.top_findings.slice(0, 3).map((finding) => (
              <FindingRow key={finding.id} finding={finding} />
            ))}
          </ul>
        )}
        <p className="muted mt-4 text-sm">
          As of {timestamp(data.as_of)}. KPIs are team-level only.
        </p>
      </Panel>
    </div>
  );
}

export function DashboardView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => (
        <>
          <CallbackNotice />
          <DashboardContent key={slug} slug={slug} role={me.role} />
        </>
      )}
    </RequireTenant>
  );
}
