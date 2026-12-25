"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { findingSubject } from "@/shared/lib/format";
import {
  findingStatusName,
  ruleName,
  severityName,
} from "@/shared/lib/labels";

const FILTERS: Record<string, string[]> = {
  severity: ["critical", "high", "warning", "medium", "low", "info"],
  status: ["open", "acknowledged", "resolved"],
};

/** The known filter values of a query; anything else is dropped. */
function filterQuery(search: Pick<URLSearchParams, "get"> | null): string {
  const known = new URLSearchParams();
  for (const [key, values] of Object.entries(FILTERS)) {
    const value = search?.get(key);
    if (value && values.includes(value)) known.set(key, value);
  }
  return known.toString();
}

// The address holds the filters, so Back and reload keep them. replaceState adds
// no history entry and moves neither focus nor scroll.
function showFilters(severity: string, status: string): void {
  const query = filterQuery(new URLSearchParams({ severity, status }));
  window.history.replaceState(
    null,
    "",
    query ? `?${query}` : window.location.pathname,
  );
}

// The same format as "Last synced" on Overview.
function detectedTime(value: string): string | null {
  if (Number.isNaN(Date.parse(value))) return null;
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  }).format(new Date(value));
}

function FindingsListContent({ slug }: { slug: string }): React.JSX.Element {
  const query = filterQuery(useSearchParams());
  const filters = new URLSearchParams(query);
  const severity = filters.get("severity") ?? "";
  const status = filters.get("status") ?? "";
  const severityRef = useRef<HTMLSelectElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingRetryFocusRef = useRef(false);
  const path = `/api/v1/tenants/${slug}/findings${query ? `?${query}` : ""}`;
  const { data, error, loading, reload } = useApi<Finding[]>(path);

  useEffect(() => {
    if (loading || !pendingRetryFocusRef.current) return;
    pendingRetryFocusRef.current = false;
    if (error) {
      retryRef.current?.focus();
    } else {
      severityRef.current?.focus();
    }
  }, [loading, error]);

  const statusMessage = loading
    ? "Loading findings…"
    : error || !data
      ? ""
      : data.length === 0
        ? query
          ? "0 findings match the selected filters."
          : "0 findings detected yet."
        : query
          ? `${data.length} finding${data.length === 1 ? "" : "s"} matching selected filters.`
          : `${data.length} finding${data.length === 1 ? "" : "s"}.`;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-4">
        <label className="min-w-40 flex-1 text-sm font-semibold">
          Severity
          <select
            ref={severityRef}
            id="findings-severity"
            className="surface shell-border mt-2 block w-full rounded border p-3"
            value={severity}
            onChange={(event) => {
              pendingRetryFocusRef.current = false;
              showFilters(event.target.value, status);
            }}
          >
            <option value="">All severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="warning">Warning</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
            <option value="info">Info</option>
          </select>
        </label>
        <label className="min-w-40 flex-1 text-sm font-semibold">
          Status
          <select
            id="findings-status"
            className="surface shell-border mt-2 block w-full rounded border p-3"
            value={status}
            onChange={(event) => {
              pendingRetryFocusRef.current = false;
              showFilters(severity, event.target.value);
            }}
          >
            <option value="">All statuses</option>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="resolved">Resolved</option>
          </select>
        </label>
        <button
          type="button"
          disabled={!severity && !status}
          onClick={() => {
            pendingRetryFocusRef.current = false;
            severityRef.current?.focus();
            showFilters("", "");
          }}
          className="rounded border border-[var(--border)] px-4 py-3 disabled:opacity-50"
        >
          Clear filters
        </button>
      </div>
      <p role="status" aria-live="polite" className="sr-only">
        {statusMessage}
      </p>
      {loading ? (
        <p>Loading findings…</p>
      ) : error ? (
        <Panel>
          <p role="alert">{error}</p>
          <button
            ref={retryRef}
            type="button"
            onClick={() => {
              pendingRetryFocusRef.current = true;
              reload();
            }}
            className="mt-4 rounded border border-[var(--border)] px-4 py-2"
          >
            Retry
          </button>
        </Panel>
      ) : !data ? (
        <Panel>No findings data.</Panel>
      ) : (
        <Panel>
          {data.length === 0 ? (
            <p className="muted">
              {query
                ? "No findings match the selected filters."
                : "No findings have been detected yet."}
            </p>
          ) : (
            <ul>
              {data.map((finding) => (
                <li
                  key={finding.id}
                  className="border-t border-[var(--border)] py-3 first:border-t-0"
                >
                  <Link
                    className="font-semibold text-[var(--primary)] underline"
                    href={`/findings/${finding.id}${query ? `?${query}` : ""}`}
                  >
                    {finding.title}
                    {findingSubject(finding.evidence) ? (
                      <>
                        {" "}
                        <span className="block [overflow-wrap:anywhere]">
                          {findingSubject(finding.evidence)}
                        </span>
                      </>
                    ) : null}
                  </Link>
                  <p className="muted mt-1 text-sm">
                    {severityName(finding.severity)} severity ·{" "}
                    {findingStatusName(finding.status)} ·{" "}
                    {ruleName(finding.rule_id)}
                    {detectedTime(finding.detected_at) ? (
                      <>
                        {" · detected "}
                        <time dateTime={finding.detected_at}>
                          {detectedTime(finding.detected_at)}
                        </time>
                      </>
                    ) : null}
                  </p>
                </li>
              ))}
            </ul>
          )}
          <p className="muted mt-4 text-sm">
            Findings are team-, repo-, or module-level. They never name an
            individual or carry a per-person score.
          </p>
        </Panel>
      )}
    </div>
  );
}

export function FindingsListView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <FindingsListContent slug={slug} />}
    </RequireTenant>
  );
}
