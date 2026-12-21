"use client";

import { useApi } from "@/shared/api/useApi";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { PulseAggregatePanel } from "./PulseAggregatePanel";
import { PulseSurveyForm } from "./PulseSurveyForm";

function PulseContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const aggregateApi = useApi<unknown>(
    `/api/v1/tenants/${slug}/pulse/aggregate`,
  );

  return (
    <div className="space-y-6">
      <PulseSurveyForm
        slug={slug}
        role={role}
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
