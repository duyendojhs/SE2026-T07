"use client";

import { useApi } from "@/shared/api/useApi";
import type { ConsentsPayload, PerceptionGapPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { PulseAggregatePanel } from "./PulseAggregatePanel";
import { PulseSurveyForm, type PulseConsentState } from "./PulseSurveyForm";

function targetLabel(source: string): string {
  if (source === "agreement") return "Target: team agreement";
  if (source === "baseline_6w")
    return "Target: 6-week median (no agreement set)";
  return `Target: ${source}`;
}

function PerceptionGapPanel({
  data,
  loading,
  error,
  onRetry,
}: {
  data: PerceptionGapPayload | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}): React.JSX.Element {
  return (
    <Panel>
      <h2 className="text-xl font-semibold">Perception Gap</h2>
      <p className="muted mt-1 text-sm">
        Team-level signals from the last 21 days. Each score runs from 0 to 1;
        higher is better.
      </p>
      {loading ? (
        <p role="status" className="muted mt-3">
          Loading Perception Gap…
        </p>
      ) : error ? (
        <div className="mt-3">
          <p role="alert" className="break-words [overflow-wrap:anywhere]">
            {error}
          </p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 rounded border border-[#7c8aa0] px-4 py-2 text-sm"
          >
            Retry Perception Gap
          </button>
        </div>
      ) : !data ? (
        <p className="muted mt-3">Perception Gap data unavailable.</p>
      ) : data.status === "insufficient_data" ? (
        <div className="mt-3 space-y-1 text-sm">
          <p className="font-medium">Insufficient data</p>
          <p className="muted">
            Need at least {data.min_n} merged PRs and {data.min_n} reviews in
            the last 21 days to compute flow and collaboration scores.
          </p>
          <p className="muted">
            Currently counted: {data.merged_prs} merged PRs ·{" "}
            {data.reviews_counted} reviews · {targetLabel(data.target_source)}
          </p>
        </div>
      ) : (
        <div className="mt-4 space-y-4">
          <dl className="grid gap-4 sm:grid-cols-3">
            <div className="surface shell-border rounded-lg border p-3">
              <dt className="muted text-xs">Flow score</dt>
              <dd className="mt-1 text-2xl font-bold">
                {data.flow_score !== null ? data.flow_score.toFixed(2) : "—"}
              </dd>
              <dd className="muted mt-1 text-xs">
                How far the median PR cycle time is below the target. 0 means at
                or above the target.
              </dd>
            </div>
            <div className="surface shell-border rounded-lg border p-3">
              <dt className="muted text-xs">Collaboration score</dt>
              <dd className="mt-1 text-2xl font-bold">
                {data.collab_score !== null
                  ? data.collab_score.toFixed(2)
                  : "—"}
              </dd>
              <dd className="muted mt-1 text-xs">
                How evenly reviews are shared across the team.
              </dd>
            </div>
            <div className="surface shell-border rounded-lg border p-3">
              <dt className="muted text-xs">Composite</dt>
              <dd className="mt-1 text-2xl font-bold">
                {data.composite !== null ? data.composite.toFixed(2) : "—"}
              </dd>
              <dd className="muted mt-1 text-xs">Average of the two scores.</dd>
            </div>
          </dl>
          <p className="muted text-xs">
            {targetLabel(data.target_source)} · {data.merged_prs} merged PRs ·{" "}
            {data.reviews_counted} reviews counted
          </p>
        </div>
      )}
    </Panel>
  );
}

function PulseContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const canSubmit = role === "owner" || role === "member";
  const aggregateApi = useApi<unknown>(
    `/api/v1/tenants/${slug}/pulse/aggregate`,
  );
  const perceptionGapApi = useApi<PerceptionGapPayload>(
    `/api/v1/tenants/${slug}/pulse/perception-gap`,
  );
  const consentsApi = useApi<ConsentsPayload>(
    canSubmit ? `/api/v1/tenants/${slug}/me/consents` : null,
  );

  let pulseConsent: PulseConsentState;
  if (!canSubmit) {
    pulseConsent = "not_granted";
  } else if (consentsApi.error) {
    pulseConsent = "error";
  } else if (consentsApi.data) {
    const pulseScope = consentsApi.data.scopes.find(
      (scope) => scope.scope === "pulse",
    );
    pulseConsent = pulseScope?.granted === true ? "granted" : "not_granted";
  } else {
    pulseConsent = "loading";
  }

  return (
    <div className="space-y-6">
      <PulseSurveyForm
        slug={slug}
        role={role}
        pulseConsent={pulseConsent}
        onRetryConsent={consentsApi.reload}
        onSubmitted={aggregateApi.reload}
      />
      <PulseAggregatePanel
        data={aggregateApi.data}
        loading={aggregateApi.loading}
        error={aggregateApi.error}
        onRetry={aggregateApi.reload}
      />
      <PerceptionGapPanel
        data={perceptionGapApi.data}
        loading={perceptionGapApi.loading}
        error={perceptionGapApi.error}
        onRetry={perceptionGapApi.reload}
      />
    </div>
  );
}

export function PulseView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => {
        const identityKey = JSON.stringify([
          slug,
          me.github_id,
          me.member_id,
          me.login,
          me.role,
        ]);
        return <PulseContent key={identityKey} slug={slug} role={me.role} />;
      }}
    </RequireTenant>
  );
}
