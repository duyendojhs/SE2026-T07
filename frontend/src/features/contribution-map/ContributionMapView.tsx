"use client";

import { useEffect, useRef } from "react";
import { useApi } from "@/shared/api/useApi";
import type { ContributionMapPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

function ContributionMapContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<ContributionMapPayload>(
    `/api/v1/tenants/${slug}/contribution-map`,
  );
  const restoreFocusRef = useRef(false);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const tableRegionRef = useRef<HTMLDivElement>(null);
  const emptyStateRef = useRef<HTMLParagraphElement>(null);
  const noDataRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    restoreFocusRef.current = false;
  }, [slug]);

  useEffect(() => {
    if (loading || !restoreFocusRef.current) return;
    restoreFocusRef.current = false;
    if (error) {
      retryButtonRef.current?.focus();
    } else if (!data) {
      noDataRef.current?.focus();
    } else if (data.members.length === 0) {
      emptyStateRef.current?.focus();
    } else {
      tableRegionRef.current?.focus();
    }
  }, [loading, error, data]);

  const handleRetry = (): void => {
    restoreFocusRef.current = true;
    reload();
  };

  if (loading) return <p role="status">Loading contribution map…</p>;
  if (error) {
    return (
      <Panel>
        <p role="alert">{error}</p>
        <button
          ref={retryButtonRef}
          type="button"
          onClick={handleRetry}
          className="mt-4 rounded border border-[var(--border)] px-4 py-2"
        >
          Retry
        </button>
      </Panel>
    );
  }
  if (!data) {
    return (
      <Panel>
        <p ref={noDataRef} tabIndex={-1}>
          No contribution data.
        </p>
      </Panel>
    );
  }

  return (
    <div className="space-y-6">
      <Panel>
        {data.members.length === 0 ? (
          <p ref={emptyStateRef} tabIndex={-1} className="muted">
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
            <div
              ref={tableRegionRef}
              role="region"
              aria-label="Contribution map"
              tabIndex={0}
              className="overflow-x-auto rounded focus-visible:outline-offset-2"
            >
              <table className="w-full text-left text-sm">
                <caption className="sr-only">
                  Contribution map activity counts
                </caption>
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    <th scope="col" className="py-2 pr-4">
                      Member
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      PRs opened
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      Reviews
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      Issues closed
                    </th>
                    {data.commits_reliable ? (
                      <th scope="col" className="py-2 pr-4">
                        Commits
                      </th>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {data.members.map((member) => (
                    <tr
                      key={member.login}
                      className="border-b border-[var(--border)]"
                    >
                      <th
                        scope="row"
                        className="break-words py-2 pr-4 font-semibold [overflow-wrap:anywhere]"
                      >
                        {member.login}
                      </th>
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
          <p className="muted mt-2 break-words text-sm [overflow-wrap:anywhere]">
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
