"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiError, apiPost } from "@/shared/api/http";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { isWeakSignal, metaNumber } from "@/shared/lib/format";

function MetricList({ finding }: { finding: Finding }): React.JSX.Element {
  const entries = Object.entries(finding.metrics);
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
          n = {n}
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
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1">
          {entries.map(([key, value]) => (
            <div key={key} className="contents">
              <dt className="muted">{key}</dt>
              <dd>
                {typeof value === "object" && value !== null
                  ? JSON.stringify(value)
                  : String(value)}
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
  const { data, error, loading, reload } = useApi<Finding>(
    `/api/v1/tenants/${slug}/findings/${findingId}`,
  );
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const canAcknowledge = role === "owner" || role === "member";

  async function acknowledge(): Promise<void> {
    setBusy(true);
    setActionError(null);
    try {
      await apiPost<Finding>(
        `/api/v1/tenants/${slug}/findings/${findingId}/acknowledge`,
      );
      reload();
    } catch (reason) {
      setActionError(
        reason instanceof ApiError
          ? reason.message
          : "Could not acknowledge finding.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <p role="status">Loading finding…</p>;
  if (error) {
    return (
      <Panel>
        <p>{error}</p>
        <button
          type="button"
          onClick={reload}
          className="mt-4 rounded border border-[var(--border)] px-4 py-2"
        >
          Retry
        </button>
      </Panel>
    );
  }
  if (!data) return <Panel>Finding not found.</Panel>;

  return (
    <div className="space-y-6">
      <Panel>
        <h2 className="text-2xl font-semibold">{data.title}</h2>
        <p className="muted mt-2 text-sm">
          {data.severity} · {data.status} · {data.rule_id}@v
          {data.rule_version} · scope: {data.scope ?? "n/a"} · confidence:{" "}
          {data.confidence}
        </p>
        <p className="mt-4 leading-relaxed">{data.description}</p>
        <MetricList finding={data} />
        {data.status !== "acknowledged" && canAcknowledge ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => void acknowledge()}
            className="mt-5 rounded bg-[var(--primary)] px-4 py-2 font-semibold text-white"
          >
            Acknowledge finding
          </button>
        ) : null}
        {actionError ? (
          <p role="alert" className="mt-3">
            {actionError}
          </p>
        ) : null}
      </Panel>
      <Panel>
        <h2 className="text-xl font-semibold">Why this finding exists</h2>
        <dl className="mt-3 space-y-3 text-sm">
          <div>
            <dt className="font-semibold">Suggested action</dt>
            <dd className="muted mt-1">{data.action ?? "Not available."}</dd>
          </div>
          <div>
            <dt className="font-semibold">Falsification</dt>
            <dd className="muted mt-1">
              {data.falsification ?? "Not available."}
            </dd>
          </div>
          <div>
            <dt className="font-semibold">Evidence</dt>
            <dd className="muted mt-1">
              {data.evidence_links.length === 0 ? (
                "No direct links."
              ) : (
                <ul className="space-y-1">
                  {data.evidence_links.map((link) => (
                    <li key={link}>
                      <a
                        className="text-[var(--primary)] underline"
                        href={link}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {link}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </div>
        </dl>
        <Link
          href="/findings"
          className="mt-5 inline-block text-sm text-[var(--primary)] underline"
        >
          Back to findings
        </Link>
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
          slug={slug}
          findingId={findingId}
          role={me.role}
        />
      )}
    </RequireTenant>
  );
}
