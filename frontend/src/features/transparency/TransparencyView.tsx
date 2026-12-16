"use client";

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

  return (
    <div className="space-y-6">
      <Panel>
        <h2 className="text-xl font-semibold">Audit chain verification</h2>
        {verify.loading ? (
          <p role="status" className="mt-3">
            Verifying audit chain…
          </p>
        ) : verify.error ? (
          <p className="mt-3">{verify.error}</p>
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
          <p className="mt-3">{log.error}</p>
        ) : log.data && log.data.length > 0 ? (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--border)]">
                  <th className="py-2 pr-4">When</th>
                  <th className="py-2 pr-4">Action</th>
                  <th className="py-2 pr-4">Resource</th>
                  <th className="py-2 pr-4">Actor hash</th>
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
                      {entry.actor_hash.slice(0, 16)}…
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
