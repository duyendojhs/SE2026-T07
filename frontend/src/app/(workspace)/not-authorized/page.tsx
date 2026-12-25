import type { Metadata } from "next";
import { apiOrigin } from "@/shared/api/http";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { Panel } from "@/shared/components/ui/Panel";
import { ButtonLink } from "@/shared/components/ui/Button";

export const metadata: Metadata = { title: "Not authorized" };

export default function NotAuthorizedPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Not authorized"
        description="Your account is signed in, but it is not linked to an authorized workspace installation."
      />
      <Panel>
        <p className="muted">
          Install the GitHub App on your team repository, or sign in with an
          account that has access to the workspace.
        </p>
        <div className="mt-5 flex flex-wrap gap-3">
          <ButtonLink href={`${apiOrigin()}/api/v1/auth/github/install`}>
            Install GitHub App
          </ButtonLink>
          <ButtonLink
            variant="secondary"
            href={`${apiOrigin()}/api/v1/auth/github/login`}
          >
            Sign in again
          </ButtonLink>
        </div>
      </Panel>
    </>
  );
}
