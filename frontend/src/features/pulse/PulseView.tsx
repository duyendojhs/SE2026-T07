"use client";

import { useApi } from "@/shared/api/useApi";
import type { ConsentsPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { PulseAggregatePanel } from "./PulseAggregatePanel";
import { PulseSurveyForm, type PulseConsentState } from "./PulseSurveyForm";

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
