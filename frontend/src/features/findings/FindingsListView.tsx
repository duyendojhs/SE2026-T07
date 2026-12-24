"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { findingSubject } from "@/shared/lib/format";

function FindingsListContent({ slug }: { slug: string }): React.JSX.Element {
  const [severity, setSeverity] = useState("");
  const [status, setStatus] = useState("");
  const severityRef = useRef<HTMLSelectElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingRetryFocusRef = useRef(false);
  const params = new URLSearchParams();
  if (severity) params.set("severity", severity);
  if (status) params.set("status", status);
  const query = params.toString();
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
              setSeverity(event.target.value);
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
              setStatus(event.target.value);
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
            setSeverity("");
            setStatus("");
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
                    href={`/findings/${finding.id}`}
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
                    {finding.severity} · {finding.status} · {finding.rule_id}
                    @v{finding.rule_version} · detected {finding.detected_at}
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
