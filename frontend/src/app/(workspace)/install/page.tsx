import type { Metadata } from "next";
import { apiOrigin } from "@/shared/api/http";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { StatePanel } from "@/shared/components/ui/StatePanel";
import { ButtonLink } from "@/shared/components/ui/Button";
import { ConnectDrawing } from "@/shared/components/ui/Drawings";

export const metadata: Metadata = { title: "Install the GitHub App" };

export default function InstallPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Install the GitHub App"
        description="Authorize the GitHub App on your team repository so the coach can read metadata and process webhooks."
      />
      <StatePanel>
        <ConnectDrawing className="mb-5" />
        <p className="muted">
          The installation is verified against your signed-in GitHub account.
          Install on the repository you want to coach.
        </p>
        <ButtonLink
          className="mt-5"
          href={`${apiOrigin()}/api/v1/auth/github/install`}
        >
          Install GitHub App
        </ButtonLink>
      </StatePanel>
    </>
  );
}
