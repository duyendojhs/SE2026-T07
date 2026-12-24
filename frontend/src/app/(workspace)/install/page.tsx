import type { Metadata } from "next";
import { apiOrigin } from "@/shared/api/http";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { Panel } from "@/shared/components/ui/Panel";

export const metadata: Metadata = { title: "Install the GitHub App" };

export default function InstallPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Install the GitHub App"
        description="Authorize the GitHub App on your team repository so the coach can read metadata and process webhooks."
      />
      <Panel>
        <p className="muted">
          The installation is verified against your signed-in GitHub account.
          Install on the repository you want to coach.
        </p>
        <a
          className="mt-5 inline-block rounded bg-[var(--primary)] px-4 py-2 font-semibold text-white"
          href={`${apiOrigin()}/api/v1/auth/github/install`}
        >
          Install GitHub App
        </a>
      </Panel>
    </>
  );
}
