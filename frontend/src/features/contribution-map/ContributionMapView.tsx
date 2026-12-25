"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { CardShape, Loading } from "@/shared/components/ui/Loading";
import { useApi } from "@/shared/api/useApi";
import type { ContributionMapPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { Notice } from "@/shared/components/ui/Notice";
import { Button } from "@/shared/components/ui/Button";
import { Badge } from "@/shared/components/ui/Badge";

// Stays put while the table scrolls sideways; the inset shadow is its right edge.
const MEMBER_CELL =
  "sticky left-0 bg-[var(--surface)] py-3 pr-1.5 text-left shadow-[inset_-1px_0_0_var(--border)] sm:shadow-none";

const NUMBER_CELL = "py-3 pl-1.5 text-right tabular-nums sm:pl-4 sm:pr-2";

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

  if (loading)
    return (
      <Loading label="Loading contribution map…">
        <CardShape body="h-96" />
      </Loading>
    );
  if (error) {
    return (
      <Panel>
        <Notice tone="danger">
          <p role="alert">{error}</p>
        </Notice>
        <Button
          ref={retryButtonRef}
          type="button"
          onClick={handleRetry}
          className="mt-4"
        >
          Retry
        </Button>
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
            <Link
              href="/settings/consents"
              className="mt-3 inline-flex min-h-6 items-center font-semibold text-[var(--primary)] underline"
            >
              Open consent settings
            </Link>
          </div>
        ) : (
          <div>
            {data.members.length < 6 ? (
              <p className="mb-4 text-sm">
                <Badge tone="warning">Weak signal</Badge>{" "}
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
              <table className="w-full text-xs sm:text-sm">
                <caption className="sr-only">
                  Contribution map activity counts
                </caption>
                <thead>
                  <tr className="muted border-b border-[var(--border)]">
                    <th scope="col" className={MEMBER_CELL}>
                      Member (A–Z)
                    </th>
                    <th scope="col" className={NUMBER_CELL}>
                      PRs opened
                    </th>
                    <th scope="col" className={NUMBER_CELL}>
                      Reviews
                    </th>
                    <th scope="col" className={NUMBER_CELL}>
                      Issues closed
                    </th>
                    {data.commits_reliable ? (
                      <th scope="col" className={NUMBER_CELL}>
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
                        className={`${MEMBER_CELL} break-words font-mono font-semibold [overflow-wrap:anywhere]`}
                      >
                        {/* Narrow enough at 320 px to leave two number columns. */}
                        <span className="block w-max max-w-[5.25rem] sm:max-w-[20rem]">
                          {member.login}
                        </span>
                      </th>
                      <td className={NUMBER_CELL}>{member.prs_opened}</td>
                      <td className={NUMBER_CELL}>{member.reviews}</td>
                      <td className={NUMBER_CELL}>{member.issues_closed}</td>
                      {data.commits_reliable ? (
                        <td className={NUMBER_CELL}>{member.commits}</td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Panel>
      {!data.commits_reliable ? (
        <Panel>
          <h2 className="text-base font-semibold">Commit counts are hidden</h2>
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
