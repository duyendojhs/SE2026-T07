"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { ApiError, apiPost } from "@/shared/api/http";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import {
  findingSubject,
  formatNumber,
  isWeakSignal,
  metaNumber,
} from "@/shared/lib/format";
import {
  confidenceName,
  findingSample,
  findingStatusName,
  metricName,
  ruleClearsWhen,
  ruleName,
  scopeName,
  severityName,
} from "@/shared/lib/labels";

function isFindingPayload(value: unknown): value is Finding {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Partial<Finding>;
  return (
    typeof candidate.id === "string" &&
    typeof candidate.status === "string" &&
    typeof candidate.title === "string" &&
    typeof candidate.metrics === "object" &&
    candidate.metrics !== null &&
    Array.isArray(candidate.evidence_links)
  );
}

function resolvedSentence(resolvedAt: string | null): string {
  if (!resolvedAt) return "This finding is resolved.";
  const date = new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  }).format(new Date(resolvedAt));
  return `This finding was resolved on ${date}.`;
}

function MetricList({ finding }: { finding: Finding }): React.JSX.Element {
  // The sample size and the weak-signal flag are shown above the list.
  const entries = Object.entries(finding.metrics).filter(
    ([key]) => key !== "n" && key !== "weak_signal",
  );
  const n = metaNumber(
    { key: "n", value: null, as_of: "", n: 0, unit: "", meta: finding.metrics },
    "n",
  );
  const weak =
    typeof finding.metrics.weak_signal === "boolean"
      ? finding.metrics.weak_signal
      : isWeakSignal({
          key: "n",
          value: null,
          as_of: "",
          n: n ?? 0,
          unit: "",
        });
  return (
    <div className="mt-3 space-y-2 text-sm">
      {n !== null ? (
        <p className="muted">
          {findingSample(finding.rule_id, n)}
          {weak ? (
            <>
              {" "}
              <span className="rounded bg-amber-100 px-2 py-1 text-xs font-semibold text-amber-900">
                Weak signal
              </span>
            </>
          ) : null}
        </p>
      ) : null}
      {entries.length > 0 ? (
        <dl className="grid grid-cols-1 gap-y-2 sm:gap-y-1">
          {entries.map(([key, value]) => (
            <div
              key={key}
              className="grid min-w-0 grid-cols-1 gap-x-4 sm:grid-cols-2"
            >
              <dt className="muted min-w-0 break-words [overflow-wrap:anywhere]">
                {metricName(key)}
              </dt>
              <dd className="min-w-0 break-words [overflow-wrap:anywhere]">
                {typeof value === "number" ? formatNumber(value) : "—"}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

function FindingDetailContent({
  slug,
  findingId,
  role,
}: {
  slug: string;
  findingId: string;
  role: string | null;
}): React.JSX.Element {
  const { data, error, errorStatus, loading, reload } = useApi<Finding>(
    `/api/v1/tenants/${slug}/findings/${findingId}`,
  );
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [ackOverride, setAckOverride] = useState<Finding | null>(null);
  const [busy, setBusy] = useState(false);
  // Hand the list its filters back; the list drops values it does not know.
  const search = useSearchParams();
  const filters = new URLSearchParams();
  for (const key of ["severity", "status"]) {
    const value = search?.get(key);
    if (value) filters.set(key, value);
  }
  const listQuery = filters.toString();
  const inFlightRef = useRef(false);
  const activeRef = useRef(true);
  const pendingFocusRef = useRef<"acknowledged" | "resolved" | "retry" | null>(
    null,
  );
  const headingRef = useRef<HTMLHeadingElement>(null);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const notFoundRef = useRef<HTMLParagraphElement>(null);
  const actionErrorId = useId();
  const canAcknowledge = role === "owner" || role === "member";
  const activeData = data ?? ackOverride;

  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
    };
  }, []);

  useEffect(() => {
    const pending = pendingFocusRef.current;
    if (!pending) return;
    if (pending === "acknowledged" && activeData?.status === "acknowledged") {
      pendingFocusRef.current = null;
      headingRef.current?.focus();
      return;
    }
    if (pending === "resolved" && activeData?.status === "resolved") {
      pendingFocusRef.current = null;
      // The button is gone; move focus only if nothing else has taken it.
      if (document.activeElement === document.body) headingRef.current?.focus();
      return;
    }
    if (pending === "retry" && !loading) {
      pendingFocusRef.current = null;
      if (error) {
        (retryButtonRef.current ?? notFoundRef.current)?.focus();
      } else if (activeData) {
        headingRef.current?.focus();
      } else {
        notFoundRef.current?.focus();
      }
    }
  }, [activeData, error, loading]);

  function handleRetry(): void {
    pendingFocusRef.current = "retry";
    reload();
  }

  async function acknowledge(): Promise<void> {
    if (
      inFlightRef.current ||
      busy ||
      !canAcknowledge ||
      activeData?.status !== "open"
    ) {
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setStatusMessage("Acknowledging finding…");
    try {
      const updated = await apiPost<Finding>(
        `/api/v1/tenants/${slug}/findings/${findingId}/acknowledge`,
      );
      if (!activeRef.current) return;
      if (isFindingPayload(updated) && updated.status === "acknowledged") {
        setAckOverride(updated);
        setStatusMessage("Finding acknowledged.");
        pendingFocusRef.current = "acknowledged";
        reload();
      } else {
        setStatusMessage("");
        setActionError("Could not confirm finding acknowledgement.");
      }
    } catch (reason) {
      if (!activeRef.current) return;
      setStatusMessage("");
      setActionError(
        reason instanceof ApiError
          ? reason.message
          : "Could not acknowledge finding.",
      );
      if (reason instanceof ApiError && reason.status === 409) {
        // Keep the finding on screen while it reloads.
        setAckOverride(activeData);
        pendingFocusRef.current = "resolved";
        reload();
      }
    } finally {
      inFlightRef.current = false;
      if (activeRef.current) setBusy(false);
    }
  }

  const backLink = (
    <Link
      href={listQuery ? `/findings?${listQuery}` : "/findings"}
      className="mt-5 inline-flex min-h-[24px] items-center text-sm text-[var(--primary)] underline"
    >
      Back to findings
    </Link>
  );

  if (loading && !activeData) return <p role="status">Loading finding…</p>;
  if (error && !activeData) {
    // 422 is a malformed id: retrying cannot help either.
    const missing = errorStatus === 404 || errorStatus === 422;
    return (
      <Panel>
        <p
          ref={notFoundRef}
          tabIndex={-1}
          role="alert"
          className="break-words [overflow-wrap:anywhere]"
        >
          {missing
            ? "This finding does not exist or is no longer available."
            : error}
        </p>
        {missing ? null : (
          <button
            ref={retryButtonRef}
            type="button"
            onClick={handleRetry}
            className="mr-4 mt-4 rounded border border-[var(--border)] px-4 py-2"
          >
            Retry
          </button>
        )}
        {backLink}
      </Panel>
    );
  }
  if (!activeData) {
    return (
      <Panel>
        <p ref={notFoundRef} tabIndex={-1}>
          Finding not found.
        </p>
      </Panel>
    );
  }

  const subject = findingSubject(activeData.evidence);

  return (
    <div className="space-y-6">
      <Panel>
        <h2
          ref={headingRef}
          tabIndex={-1}
          className="break-words text-2xl font-semibold [overflow-wrap:anywhere]"
        >
          {activeData.title}
        </h2>
        {subject ? (
          <p className="mt-2 font-semibold break-words [overflow-wrap:anywhere]">
            {subject}
          </p>
        ) : null}
        <p className="muted mt-2 break-words text-sm [overflow-wrap:anywhere]">
          {severityName(activeData.severity)} severity ·{" "}
          {findingStatusName(activeData.status)} ·{" "}
          {ruleName(activeData.rule_id)} ·{" "}
          {activeData.scope ? `${scopeName(activeData.scope)} · ` : ""}
          {confidenceName(activeData.confidence)}
        </p>
        {activeData.description !== activeData.action ? (
          <p className="mt-4 break-words leading-relaxed [overflow-wrap:anywhere]">
            {activeData.description}
          </p>
        ) : null}
        <MetricList finding={activeData} />
        {activeData.status === "resolved" ? (
          <p className="mt-4 text-sm">
            {resolvedSentence(activeData.resolved_at)}
          </p>
        ) : null}
        {activeData.status === "open" && canAcknowledge ? (
          <button
            type="button"
            aria-disabled={busy}
            aria-busy={busy}
            aria-describedby={actionError ? actionErrorId : undefined}
            onClick={() => void acknowledge()}
            className={`mt-5 rounded bg-[var(--primary)] px-4 py-2 font-semibold text-white${
              busy ? " cursor-wait opacity-70" : ""
            }`}
          >
            {busy ? "Acknowledging…" : "Acknowledge finding"}
          </button>
        ) : null}
        <p
          role="status"
          aria-live="polite"
          className={statusMessage ? "mt-3 text-sm" : "sr-only"}
        >
          {statusMessage}
        </p>
        {actionError ? (
          <p
            id={actionErrorId}
            role="alert"
            className="mt-3 break-words [overflow-wrap:anywhere]"
          >
            {actionError}
          </p>
        ) : null}
        {error ? (
          <p role="alert" className="mt-3 break-words [overflow-wrap:anywhere]">
            {error}
          </p>
        ) : null}
      </Panel>
      <Panel>
        <h2 className="text-xl font-semibold">Why this finding exists</h2>
        <dl className="mt-3 space-y-3 text-sm">
          <div className="min-w-0">
            <dt className="font-semibold">Suggested action</dt>
            <dd className="muted mt-1 min-w-0 break-words [overflow-wrap:anywhere]">
              {activeData.action ?? "Not available."}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="font-semibold">When this no longer applies</dt>
            <dd className="muted mt-1 min-w-0 break-words [overflow-wrap:anywhere]">
              {/* The API sends one only for a definition it still ships. */}
              {activeData.falsification
                ? ruleClearsWhen(activeData.rule_id, activeData.evidence)
                : "Not available."}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="font-semibold">Evidence</dt>
            <dd className="muted mt-1 min-w-0">
              {activeData.evidence_links.length === 0 ? (
                "No direct links."
              ) : (
                <ul className="space-y-1">
                  {activeData.evidence_links.map((link) => (
                    <li key={link} className="min-w-0">
                      <a
                        className="inline-block min-h-[24px] break-all py-1 text-[var(--primary)] underline [overflow-wrap:anywhere]"
                        href={link}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {link}
                        <span className="sr-only"> (opens in a new tab)</span>
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </div>
        </dl>
        {backLink}
      </Panel>
    </div>
  );
}

export function FindingDetailView({
  findingId,
}: {
  findingId: string;
}): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => (
        <FindingDetailContent
          key={`${slug}:${findingId}`}
          slug={slug}
          findingId={findingId}
          role={me.role}
        />
      )}
    </RequireTenant>
  );
}
