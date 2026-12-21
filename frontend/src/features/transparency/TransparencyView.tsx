"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useApi } from "@/shared/api/useApi";
import type { AuditEntry, AuditVerifyPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

function verdict(valid: AuditVerifyPayload["valid"]): {
  label: string;
  tone: string;
} {
  if (valid === true) {
    return { label: "Chain valid", tone: "bg-emerald-100 text-emerald-900" };
  }
  if (valid === false) {
    return { label: "Chain invalid", tone: "bg-red-100 text-red-900" };
  }
  return { label: "Unknown", tone: "bg-amber-100 text-amber-900" };
}

function TransparencyContent({ slug }: { slug: string }): React.JSX.Element {
  const verify = useApi<AuditVerifyPayload>(
    `/api/v1/tenants/${slug}/audit/verify`,
  );
  const log = useApi<AuditEntry[]>(`/api/v1/tenants/${slug}/audit?limit=20`);
  const verifyHeadingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (window.location.hash !== "#audit-verification") return;
    const heading = verifyHeadingRef.current;
    if (!heading) return;
    heading.scrollIntoView?.({ block: "start" });
    heading.focus({ preventScroll: true });
  }, []);

  return (
    <div className="space-y-6">
      <Panel>
        <h2
          id="audit-verification"
          ref={verifyHeadingRef}
          tabIndex={-1}
          className="scroll-mt-6 text-xl font-semibold"
        >
          Audit chain verification
        </h2>
        {verify.loading ? (
          <p role="status" className="mt-3">
            Verifying audit chain…
          </p>
        ) : verify.error ? (
          <div role="alert" className="mt-3 space-y-3">
            <p>{verify.error}</p>
            <button
              type="button"
              onClick={verify.reload}
              className="rounded border border-[var(--border)] px-4 py-2 text-sm"
            >
              Retry
            </button>
          </div>
        ) : verify.data ? (
          <div className="mt-3 space-y-2 text-sm">
            <p>
              <span
                className={`rounded px-2 py-1 text-xs font-semibold ${verdict(verify.data.valid).tone}`}
                data-testid="audit-verdict"
              >
                {verdict(verify.data.valid).label}
              </span>
            </p>
            <p>
              Checked entries:{" "}
              <strong data-testid="audit-checked">
                {verify.data.checked_entries}
              </strong>
            </p>
            {verify.data.reason ? (
              <p className="muted">Reason: {verify.data.reason}</p>
            ) : null}
            {verify.data.checkpoint_id ? (
              <p className="muted">
                Latest checkpoint: {verify.data.checkpoint_id}
              </p>
            ) : null}
          </div>
        ) : null}
      </Panel>
      <Panel>
        <h2 className="text-xl font-semibold">Recent audit entries</h2>
        {log.loading ? (
          <p role="status" className="mt-3">
            Loading audit entries…
          </p>
        ) : log.error ? (
          <div role="alert" className="mt-3 space-y-3">
            <p>{log.error}</p>
            <button
              type="button"
              onClick={log.reload}
              className="rounded border border-[var(--border)] px-4 py-2 text-sm"
            >
              Retry
            </button>
          </div>
        ) : log.data && log.data.length > 0 ? (
          <div
            className="mt-3 overflow-x-auto"
            tabIndex={0}
            role="region"
            aria-label="Recent audit entries"
          >
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--border)]">
                  <th scope="col" className="py-2 pr-4">
                    When
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    Action
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    Resource
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    Actor hash
                  </th>
                </tr>
              </thead>
              <tbody>
                {log.data.map((entry) => (
                  <tr
                    key={entry.id}
                    className="border-b border-[var(--border)]"
                  >
                    <td className="py-2 pr-4">{entry.created_at}</td>
                    <td className="py-2 pr-4">{entry.action}</td>
                    <td className="py-2 pr-4">{entry.resource}</td>
                    <td className="py-2 pr-4 font-mono text-xs">
                      {entry.actor_hash.length > 16
                        ? `${entry.actor_hash.slice(0, 16)}…`
                        : entry.actor_hash}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted mt-3">No audit entries yet.</p>
        )}
        <p className="muted mt-4 text-sm">
          Audit entries are append-only and chained with SHA-256 hashes. Actor
          identities are stored as HMAC hashes, never raw logins. Read the{" "}
          <Link href="/privacy" className="text-[var(--primary)] underline">
            privacy statement
          </Link>
          .
        </p>
      </Panel>
    </div>
  );
}

export function TransparencyView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <TransparencyContent slug={slug} />}
    </RequireTenant>
  );
}
