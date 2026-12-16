"use client";

import Link from "next/link";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

function FindingsListContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<Finding[]>(
    `/api/v1/tenants/${slug}/findings`,
  );

  if (loading) return <p role="status">Loading findings…</p>;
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
  if (!data) return <Panel>No findings data.</Panel>;

  return (
    <Panel>
      {data.length === 0 ? (
        <p className="muted">No findings have been detected yet.</p>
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
                {finding.severity} · {finding.status} · {finding.rule_id}@v
                {finding.rule_version} · detected {finding.detected_at}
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
  );
}

export function FindingsListView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <FindingsListContent slug={slug} />}
    </RequireTenant>
  );
}
