"use client";

import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

function FindingsListContent({ slug }: { slug: string }): React.JSX.Element {
  const [severity, setSeverity] = useState("");
  const [status, setStatus] = useState("");
  const params = new URLSearchParams();
  if (severity) params.set("severity", severity);
  if (status) params.set("status", status);
  const query = params.toString();
  const path = `/api/v1/tenants/${slug}/findings${query ? `?${query}` : ""}`;
  const { data, error, loading, reload } = useApi<Finding[]>(path);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-4">
        <label className="min-w-40 flex-1 text-sm font-semibold">
          Severity
          <select
            id="findings-severity"
            className="surface shell-border mt-2 block w-full rounded border p-3"
            value={severity}
            onChange={(event) => setSeverity(event.target.value)}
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
            onChange={(event) => setStatus(event.target.value)}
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
            setSeverity("");
            setStatus("");
          }}
          className="rounded border border-[var(--border)] px-4 py-3 disabled:opacity-50"
        >
          Clear filters
        </button>
      </div>
      {loading ? (
        <p role="status">Loading findings…</p>
      ) : error ? (
        <Panel>
          <p role="alert">{error}</p>
          <button
            type="button"
            onClick={reload}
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
