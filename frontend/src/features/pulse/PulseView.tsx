"use client";

import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { PulseSurveyForm } from "./PulseSurveyForm";

function PulseContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  return (
    <div className="space-y-6">
      <PulseSurveyForm slug={slug} role={role} onSubmitted={() => {}} />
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
