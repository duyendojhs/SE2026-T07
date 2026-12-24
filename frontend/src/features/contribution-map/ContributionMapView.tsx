"use client";

import { useEffect, useRef } from "react";
import { useApi } from "@/shared/api/useApi";
import type { ContributionMapPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

// Stays put while the table scrolls sideways; the inset shadow is its right edge.
const MEMBER_CELL =
  "sticky left-0 bg-[var(--surface)] py-2 pr-2 shadow-[inset_-1px_0_0_var(--border)]";

// Codes from _commit_reliability in the API; an unknown one is shown as it is.
const REASON_TEXT: Record<string, string> = {
  commits_without_author_login:
    "Some stored commits have no recorded author, so they cannot be credited to a member.",
  squash_merge_sha_not_in_stored_commits:
    "The merge commits of some merged pull requests are missing from the stored data, so commit counts would be incomplete.",
};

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

  const reasons = data.commits_unreliable_reasons.map(
    (code) => REASON_TEXT[code] ?? code,
  );

  return (
    <div className="space-y-6">
      <Panel>
        {data.members.length === 0 ? (
          <div>
            <p ref={emptyStateRef} tabIndex={-1} className="muted">
              No members have opted in to the contribution map yet. Each member
              enables it under Consents.
            </p>
            <a
              href="/settings/consents"
              className="mt-3 inline-block font-semibold underline"
            >
              Open consent settings
            </a>
          </div>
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
                    <th scope="col" className={MEMBER_CELL}>
                      Member
                    </th>
                    <th scope="col" className="py-2 pl-1 pr-2 sm:pl-3 sm:pr-4">
                      PRs opened
                    </th>
                    <th scope="col" className="py-2 pr-2 sm:pr-4">
                      Reviews
                    </th>
                    <th scope="col" className="py-2 pr-2 sm:pr-4">
                      Issues closed
                    </th>
                    {data.commits_reliable ? (
                      <th scope="col" className="py-2 pr-2 sm:pr-4">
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
                        className={`${MEMBER_CELL} break-words font-semibold [overflow-wrap:anywhere]`}
                      >
                        {/* Narrow enough at 320 px to leave two number columns. */}
                        <span className="block w-max max-w-[5.25rem] sm:max-w-[20rem]">
                          {member.login}
                        </span>
                      </th>
                      <td className="py-2 pl-1 pr-2 sm:pl-3 sm:pr-4">
                        {member.prs_opened}
                      </td>
                      <td className="py-2 pr-2 sm:pr-4">{member.reviews}</td>
                      <td className="py-2 pr-2 sm:pr-4">
                        {member.issues_closed}
                      </td>
                      {data.commits_reliable ? (
                        <td className="py-2 pr-2 sm:pr-4">{member.commits}</td>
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
            counts.
          </p>
          {reasons.length > 1 ? (
            <ul className="muted mt-2 list-disc break-words pl-5 text-sm [overflow-wrap:anywhere]">
              {reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          ) : (
            <p className="muted mt-2 break-words text-sm [overflow-wrap:anywhere]">
              Reason: {reasons[0] ?? "unknown."}
            </p>
          )}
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
