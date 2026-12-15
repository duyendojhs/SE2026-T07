"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ApiError, configuredFindingsApi, errorMessage } from "./api";
import { githubEvidenceUrl } from "./contract";
import type { Finding, Session } from "./contract";

const factLabels: Record<string, string> = {
  stale_pr_count: "Stale pull requests",
  "stale_pr_count.n": "Pull request sample size",
  "stale_pr_count.meta.stale_after_days": "Staleness window (days)",
  stale_issue_count: "Stale issues",
  "stale_issue_count.n": "Issue sample size",
  "stale_issue_count.meta.stale_after_days": "Staleness window (days)",
  wip_count: "Open pull requests",
  "wip_count.meta.draft_n": "Excluded draft pull requests",
  review_concentration_hhi: "Review concentration",
  "review_concentration_hhi.n": "Human review sample size",
  "review_concentration_hhi.meta.bot_reviews_excluded": "Bot reviews excluded",
  review_latency_hours: "Median review latency (hours)",
  "review_latency_hours.n": "Reviewed PR sample size",
  pr_changed_lines: "Changed lines",
  first_approval_minutes: "Minutes to first approval",
  review_comment_count: "Review comments",
  module_author_count: "Module author count",
  module_review_count: "Module review count",
  module_pr_count: "Module pull request count",
};

function Facts({
  values,
}: {
  values: Record<string, unknown>;
}): React.JSX.Element {
  const entries = Object.entries(values).filter(
    ([key, value]) =>
      Object.prototype.hasOwnProperty.call(factLabels, key) &&
      (value === null ||
        (typeof value === "number" && Number.isFinite(value)) ||
        typeof value === "boolean"),
  );
  if (entries.length === 0)
    return (
      <p className="muted">
        {Object.keys(values).some((key) =>
          Object.prototype.hasOwnProperty.call(factLabels, key),
        )
          ? "Supported snapshot values have an unsupported format."
          : "No supported snapshot values are available."}
      </p>
    );
  return (
    <dl className="grid gap-3 sm:grid-cols-2">
      {entries.map(([key, value]) => (
        <div key={key} className="shell-border min-w-0 rounded border p-3">
          <dt className="muted text-sm">{factLabels[key]}</dt>
          <dd className="mt-1 font-semibold break-words">
            {value === null ? "Not available" : String(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function FindingDetail({
  findingId,
}: {
  findingId: string;
}): React.JSX.Element {
  const [session, setSession] = useState<Session | null>(null);
  const [finding, setFinding] = useState<Finding | null>(null);
  const [error, setError] = useState("");
  const [ackError, setAckError] = useState("");
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(false);
  const [retry, setRetry] = useState(0);
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const activeId = useRef(findingId);
  useEffect(() => {
    const controller = new AbortController();
    activeId.current = findingId;
    Promise.resolve().then(() => {
      if (controller.signal.aborted) return;
      setLoadedId(null);
      setFinding(null);
      setSession(null);
      setError("");
      setAckError("");
      setPending(false);
      setLoading(true);
    });
    const load = async () => {
      const api = configuredFindingsApi();
      const current = await api.session(controller.signal);
      const row = await api.detail(
        current.tenant_slug,
        findingId,
        controller.signal,
      );
      return { current, row };
    };
    Promise.resolve()
      .then(load)
      .then(({ current, row }) => {
        if (!controller.signal.aborted && activeId.current === findingId) {
          setSession(current);
          setFinding(row);
          setLoadedId(findingId);
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted && activeId.current === findingId) {
          setError(errorMessage(cause));
          setLoadedId(findingId);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted && activeId.current === findingId)
          setLoading(false);
      });
    return () => controller.abort();
  }, [findingId, retry]);
  async function acknowledge() {
    if (
      !session ||
      !finding ||
      pending ||
      loadedId !== findingId ||
      finding.status !== "open"
    )
      return;
    const requestedId = findingId;
    setPending(true);
    setAckError("");
    try {
      const updated = await configuredFindingsApi().acknowledge(
        session.tenant_slug,
        finding.id,
      );
      if (updated.id !== requestedId || updated.status !== "acknowledged")
        throw new Error("Invalid acknowledgement response");
      if (activeId.current === requestedId) setFinding(updated);
    } catch (cause) {
      if (activeId.current === requestedId) {
        if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
          setFinding(null);
          setSession(null);
          setError(errorMessage(cause));
        } else setAckError(errorMessage(cause));
      }
    } finally {
      if (activeId.current === requestedId) setPending(false);
    }
  }
  const links =
    (loadedId === findingId ? finding : null)?.evidence_links
      .map(githubEvidenceUrl)
      .filter((url): url is string => url !== null) ?? [];
  return (
    <div className="space-y-6">
      <Link className="text-[var(--primary)] underline" href="/findings">
        Back to findings
      </Link>
      {(loading || loadedId !== findingId) && (
        <p role="status">Loading finding…</p>
      )}
      {!loading && loadedId === findingId && error && (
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
      {!loading && loadedId === findingId && !error && finding && (
        <>
          <header>
            <h1 className="text-3xl font-bold break-words">{finding.title}</h1>
            <p className="muted mt-3 break-words">
              {finding.description || "No description supplied."}
            </p>
            <p className="muted mt-3 text-sm">
              Rule: {finding.rule_id} v{finding.rule_version} · Severity:{" "}
              {finding.severity} · Confidence: {finding.confidence} · Status:{" "}
              {finding.status}
              {` · Scope: ${finding.scope ?? "not supplied"}`}
            </p>
          </header>
          <section>
            <h2 className="mb-3 text-xl font-semibold">Recommended action</h2>
            <p>{finding.action || "No recommended action supplied."}</p>
          </section>
          <section>
            <h2 className="mb-3 text-xl font-semibold">
              What would falsify this?
            </h2>
            <p>
              {finding.falsification || "No falsification condition supplied."}
            </p>
          </section>
          <section>
            <h2 className="mb-3 text-xl font-semibold">Evidence</h2>
            <Facts values={finding.evidence} />
            <h3 className="mt-5 mb-2 font-semibold">Source links</h3>
            {links.length ? (
              <ul className="list-disc space-y-2 pl-5">
                {links.map((url) => (
                  <li key={url}>
                    <a
                      className="text-[var(--primary)] underline break-all"
                      href={url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {url}
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">
                No item-level source link was supplied for this finding.
              </p>
            )}
          </section>
          <section>
            <h2 className="mb-3 text-xl font-semibold">Metrics snapshot</h2>
            <Facts values={finding.metrics} />
          </section>
          <p className="muted text-sm">
            Detected: {finding.detected_at}
            {finding.resolved_at && ` · Resolved: ${finding.resolved_at}`}
          </p>
          {finding.status === "acknowledged" ? (
            <p role="status">Acknowledged</p>
          ) : finding.status !== "open" ? (
            <p role="status">
              Status: {finding.status}. No acknowledgement action is available.
            </p>
          ) : session?.role === "viewer" ? (
            <p>Read-only access</p>
          ) : (
            <div>
              <button
                type="button"
                className="rounded bg-[var(--primary)] px-4 py-2 text-white disabled:opacity-60"
                onClick={acknowledge}
                disabled={pending}
              >
                {pending ? "Acknowledging…" : "Acknowledge"}
              </button>
              {ackError && (
                <p className="mt-2" role="alert">
                  {ackError}
                </p>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
