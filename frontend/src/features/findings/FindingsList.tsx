"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ApiError, configuredFindingsApi, errorMessage } from "./api";
import { severities } from "./contract";
import type { Finding, Session, Severity } from "./contract";

export function FindingsList(): React.JSX.Element {
  const session = useRef<Session | null>(null);
  const [rows, setRows] = useState<Finding[]>([]);
  const [status, setStatus] = useState("");
  const [severity, setSeverity] = useState<"" | Severity>("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      const api = configuredFindingsApi();
      const current = session.current ?? (await api.session(controller.signal));
      session.current = current;
      return api.list(
        current.tenant_slug,
        { status, severity: severity || undefined },
        controller.signal,
      );
    };
    Promise.resolve()
      .then(load)
      .then((findings) => {
        if (!controller.signal.aborted) setRows(findings);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) {
          if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
            session.current = null;
            setRows([]);
          }
          setError(errorMessage(cause));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [status, severity, retry]);

  return (
    <div>
      <div className="mb-6 grid gap-4 sm:grid-cols-2">
        <label className="text-sm font-semibold">
          Status
          <select
            className="surface shell-border mt-2 block w-full rounded border p-3"
            value={status}
            onChange={(event) => {
              setLoading(true);
              setError("");
              setStatus(event.target.value);
            }}
          >
            <option value="">All statuses</option>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
          </select>
        </label>
        <label className="text-sm font-semibold">
          Severity
          <select
            className="surface shell-border mt-2 block w-full rounded border p-3"
            value={severity}
            onChange={(event) => {
              setLoading(true);
              setError("");
              setSeverity(event.target.value as Severity | "");
            }}
          >
            <option value="">All severities</option>
            {severities.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
      </div>
      {loading && <p role="status">Loading findings…</p>}
      {!loading && error && (
        <div role="alert">
          <p>{error}</p>
          <button
            type="button"
            className="mt-3 rounded border px-4 py-2"
            onClick={() => {
              setLoading(true);
              setError("");
              setRetry(retry + 1);
            }}
          >
            Try again
          </button>
        </div>
      )}
      {!loading && !error && rows.length === 0 && (
        <p>No findings match these filters.</p>
      )}
      {!loading && !error && rows.length > 0 && (
        <>
          <p className="muted mb-4 text-sm" role="status">
            Showing {rows.length} findings
          </p>
          <ul className="space-y-4">
            {rows.map((finding) => (
              <li
                key={finding.id}
                className="surface shell-border rounded-xl border p-5"
              >
                <Link
                  className="text-lg font-semibold text-[var(--primary)] underline break-words"
                  href={`/findings/${encodeURIComponent(finding.id)}`}
                >
                  {finding.title}
                </Link>
                <p className="muted mt-2 text-sm">
                  Severity: {finding.severity} · Confidence:{" "}
                  {finding.confidence} · Status: {finding.status}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
