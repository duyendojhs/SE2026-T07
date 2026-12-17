"use client";

import { useApi } from "@/shared/api/useApi";
import type { ContributionMapPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

function ContributionMapContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<ContributionMapPayload>(
    `/api/v1/tenants/${slug}/contribution-map`,
  );

  if (loading) return <p role="status">Loading contribution map…</p>;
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
  if (!data) return <Panel>No contribution data.</Panel>;

  return (
    <div className="space-y-6">
      <Panel>
        {data.members.length === 0 ? (
          <p className="muted">
            No members have opted in to the contribution map yet. Each member
            enables it under Consents.
          </p>
        ) : (
          <div>
            {data.members.length < 6 ? (
              <p className="mb-4 text-sm">
                <span className="rounded bg-amber-100 px-2 py-1 font-semibold text-amber-900">
                  Weak signal
                </span>{" "}
                <span className="muted">
                  Participating members shown: {data.members.length}
                </span>
              </p>
            ) : null}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    <th className="py-2 pr-4">Member</th>
                    <th className="py-2 pr-4">PRs opened</th>
                    <th className="py-2 pr-4">Reviews</th>
                    <th className="py-2 pr-4">Issues closed</th>
                    {data.commits_reliable ? (
                      <th className="py-2 pr-4">Commits</th>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {data.members.map((member) => (
                    <tr
                      key={member.login}
                      className="border-b border-[var(--border)]"
                    >
                      <td className="py-2 pr-4 font-semibold">
                        {member.login}
                      </td>
                      <td className="py-2 pr-4">{member.prs_opened}</td>
                      <td className="py-2 pr-4">{member.reviews}</td>
                      <td className="py-2 pr-4">{member.issues_closed}</td>
                      {data.commits_reliable ? (
                        <td className="py-2 pr-4">{member.commits}</td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        <p className="muted mt-4 text-sm">
          Raw, symmetric counts sorted alphabetically by login. There is no
          total, score, or ranking.
        </p>
      </Panel>
      {!data.commits_reliable ? (
        <Panel>
          <h2 className="text-lg font-semibold">Commit counts are hidden</h2>
          <p className="muted mt-2 text-sm">
            Stored commit data is not reliable enough to show per-member commit
            counts: {data.commits_unreliable_reasons.join(", ") || "unknown"}.
          </p>
        </Panel>
      ) : null}
    </div>
  );
}

export function ContributionMapView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <ContributionMapContent slug={slug} />}
    </RequireTenant>
  );
}
