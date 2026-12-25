"use client";

import Link from "next/link";
import { CardShape, Loading } from "@/shared/components/ui/Loading";
import { useKeptApi } from "@/shared/api/useKeptApi";
import { RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { apiUrl, failureSentence } from "@/shared/api/http";
import type { DashboardPayload, SyncRepoResult } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Contents } from "@/shared/components/layout/Contents";
import { Card } from "@/shared/components/ui/Card";
import { Notice } from "@/shared/components/ui/Notice";
import { Panel } from "@/shared/components/ui/Panel";
import { formatTimestamp } from "@/shared/lib/format";
import { Button } from "@/shared/components/ui/Button";
import { RecommendedActions } from "./Actions";
import { FlowSection, QualitySection } from "./Charts";
import { OverviewHeader, type HeaderSlots } from "./OverviewHeader";
import { ActivitySummary } from "./Summary";
import { DEFAULT_WEEKS, useWeeks } from "@/shared/lib/useWeeks";
import { syncStatusName } from "@/shared/lib/labels";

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
  success: "text-[var(--success-text)]",
  warning: "text-[var(--warning-text)]",
  error: "text-[var(--danger-text)]",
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
    <p role="status" className="mb-4 text-sm text-[var(--success-text)]">
      {notice}
    </p>
  ) : null;
}

// The API's other count names are plain words already.
function countName(key: string): string {
  return COUNT_NAMES[key] ?? (key.includes("_") ? "other records" : key);
}

function formatSyncCounts(counts: Record<string, number>): string {
  const entries = Object.entries(counts);
  if (entries.length === 0) return "no records updated";
  return entries.map(([key, value]) => `${value} ${countName(key)}`).join(", ");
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
        <Notice tone="danger">
          <p role="alert" className="break-words [overflow-wrap:anywhere]">
            {message}
          </p>
        </Notice>
      )}
      <Button
        ref={buttonRef}
        type="button"
        aria-disabled={retrying}
        onClick={retrying ? undefined : onRetry}
        className="mt-3"
      >
        {label}
      </Button>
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
  members,
  header,
}: {
  slug: string;
  role: string | null;
  /** Active members, when the API says. */
  members: number | undefined;
  header: Record<keyof HeaderSlots, HTMLElement | null>;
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
  // Which button asked, so that the result appears next to it.
  const [fromHeader, setFromHeader] = useState(false);
  const only = data?.length === 1 ? data[0] : null;
  const onlySyncing = only ? syncingRepoIds.has(only.id) : false;
  const onlyFeedback = only ? feedbackByRepo[only.id] : undefined;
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
        message = `Sync did not start. ${failureSentence(response.status)}`;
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

  const inHeader = (
    <>
      {header.pill && data && data.length > 0
        ? createPortal(
            <p className="shell-border flex min-w-0 items-center gap-2 rounded-lg border bg-[var(--surface)] px-3 py-1 text-sm">
              <span
                aria-hidden="true"
                className={`size-2 shrink-0 rounded-full ${data.every((repo) => repo.sync_status === "ready") ? "bg-[var(--success)]" : "bg-[var(--warning)]"}`}
              />
              <span className="sr-only">
                Sync state:{" "}
                {only
                  ? syncStatusName(only.sync_status)
                  : data.every((repo) => repo.sync_status === "ready")
                    ? "all synced"
                    : "not all synced"}
              </span>
              <span className="min-w-0 break-all font-semibold">
                {only ? only.full_name : `${data.length} repositories`}
              </span>
              {members === undefined ? null : (
                <span className="muted shrink-0">
                  · {members} {members === 1 ? "member" : "members"}
                </span>
              )}
            </p>,
            header.pill,
          )
        : null}
      {header.sync && only && canSync
        ? createPortal(
            <Button
              type="button"
              aria-disabled={onlySyncing}
              onClick={() => {
                setFromHeader(true);
                void handleSync(only.id);
              }}
            >
              <RefreshCw
                aria-hidden="true"
                size={16}
                className={onlySyncing ? "motion-safe:animate-spin" : ""}
              />
              {onlySyncing ? "Syncing…" : "Sync now"}
              <span className="sr-only"> for {only.full_name}</span>
            </Button>,
            header.sync,
          )
        : null}
      {header.result && fromHeader && onlyFeedback
        ? createPortal(
            <SyncFeedback feedback={onlyFeedback} pageFailed={pageFailed} />,
            header.result,
          )
        : null}
    </>
  );

  return (
    <Card id="repositories">
      {inHeader}
      <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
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
                        Status: {syncStatusName(repo.sync_status)}
                      </p>
                      <p className="muted text-sm">
                        Last synced:{" "}
                        {repo.last_synced_at ? (
                          <time dateTime={repo.last_synced_at}>
                            {formatTimestamp(repo.last_synced_at)}
                          </time>
                        ) : (
                          "No recorded sync"
                        )}
                      </p>
                    </div>
                    {canSync ? (
                      <Button
                        type="button"
                        // Not `disabled`: that would drop keyboard focus.
                        aria-disabled={isSyncing}
                        onClick={() => {
                          setFromHeader(false);
                          void handleSync(repo.id);
                        }}
                      >
                        {isSyncing ? "Syncing…" : "Sync now"}
                      </Button>
                    ) : null}
                  </div>
                  {feedback && !(fromHeader && only && header.result) ? (
                    <SyncFeedback feedback={feedback} pageFailed={pageFailed} />
                  ) : null}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Card>
  );
}

/**
 * The header and the page in one column, the contents list beside them. Its
 * width is kept while the figures load, so that nothing jumps.
 */
function Columns({
  contents,
  list,
  children,
}: {
  contents: boolean;
  list?: React.ReactNode;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <div className="flex gap-6">
      <div className="min-w-0 flex-1">{children}</div>
      {contents ? (
        <div className="hidden w-48 shrink-0 xl:block">{list}</div>
      ) : null}
    </div>
  );
}

function DashboardContent({
  slug,
  role,
  refresh,
}: {
  slug: string;
  role: string | null;
  refresh: number;
}): React.JSX.Element {
  const [weeks, setWeeks] = useWeeks();
  const { data, error, loading, reloading, reload } =
    useKeptApi<DashboardPayload>(
      `/api/v1/tenants/${slug}/dashboard${weeks === DEFAULT_WEEKS ? "" : `?weeks=${weeks}`}`,
    );
  const [contents, setContents] = useState(true);
  const [pill, setPill] = useState<HTMLElement | null>(null);
  const [sync, setSync] = useState<HTMLElement | null>(null);
  const [result, setResult] = useState<HTMLElement | null>(null);
  const [feedbackByRepo, setFeedbackByRepo] = useState<
    Record<string, RepoSyncFeedback>
  >({});

  // Only a change of `refresh` asks again, never the first render.
  const seenRefresh = useRef(refresh);
  useEffect(() => {
    if (seenRefresh.current === refresh) return;
    seenRefresh.current = refresh;
    reload();
  }, [refresh, reload]);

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

  const shownWeeks = data?.analytics?.weeks ?? null;
  const header = (
    <OverviewHeader
      slots={{ pill: setPill, sync: setSync, result: setResult }}
      window={{
        weeks,
        onWeeks: setWeeks,
        shownWeeks,
        updating: reloading && shownWeeks !== null && shownWeeks !== weeks,
        contents,
        onContents: () => setContents((value) => !value),
      }}
    />
  );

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

  function body(): React.JSX.Element {
    if (loading)
      return (
        <Loading label="Loading dashboard…" className="space-y-8">
          <div className="grid gap-4 md:grid-cols-3">
            <CardShape body="h-12" />
            <CardShape body="h-12" />
            <CardShape body="h-12" />
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <CardShape body="h-48" />
            <CardShape body="h-48" />
            <CardShape body="h-48" />
            <CardShape body="h-48" />
          </div>
        </Loading>
      );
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
    return (
      <div ref={contentRef} tabIndex={-1} className="space-y-8 rounded">
        {failure}
        <ActivitySummary data={data} />
        {data.analytics ? (
          <>
            <FlowSection analytics={data.analytics} />
            <QualitySection analytics={data.analytics} />
          </>
        ) : null}
        <RecommendedActions data={data} />
        <RepositorySyncStatus
          key={slug}
          slug={slug}
          role={role}
          members={data.analytics?.members?.active_n}
          header={{ pill, sync, result }}
          feedbackByRepo={feedbackByRepo}
          onFeedback={handleSyncFeedback}
          onSynced={reload}
          pageFailed={error !== null}
        />
      </div>
    );
  }

  return (
    <Columns
      contents={contents}
      list={
        data ? (
          <Contents
            items={data.analytics ? SECTIONS : SECTIONS_WITHOUT_CHARTS}
          />
        ) : null
      }
    >
      {header}
      {body()}
    </Columns>
  );
}

const SECTIONS = [
  { id: "activity-summary", label: "Activity summary" },
  { id: "flow", label: "Flow & cycle time" },
  { id: "quality", label: "Quality & aging" },
  { id: "recommended-actions", label: "Recommended actions" },
  { id: "repositories", label: "Repositories" },
] as const;
const SECTIONS_WITHOUT_CHARTS = SECTIONS.filter(
  ({ id }) => id !== "flow" && id !== "quality",
);

export function DashboardView({
  refresh = 0,
}: {
  /** Counts changes made elsewhere on the page that the figures depend on. */
  refresh?: number;
}): React.JSX.Element {
  return (
    <RequireTenant
      header={
        <Columns contents>
          <OverviewHeader />
        </Columns>
      }
    >
      {({ slug, me }) => (
        <>
          <CallbackNotice />
          <DashboardContent
            key={slug}
            slug={slug}
            role={me.role}
            refresh={refresh}
          />
        </>
      )}
    </RequireTenant>
  );
}
