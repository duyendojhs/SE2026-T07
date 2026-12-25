import { ShieldAlert } from "lucide-react";
import type { Metadata } from "next";
import { apiOrigin } from "@/shared/api/http";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { StatePanel } from "@/shared/components/ui/StatePanel";
import { ButtonLink } from "@/shared/components/ui/Button";

export const metadata: Metadata = { title: "Not authorized" };

export default function NotAuthorizedPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Not authorized"
        description="Your account is signed in, but it is not linked to an authorized workspace installation."
      />
      <StatePanel icon={ShieldAlert}>
        <p className="muted">
          Install the GitHub App on your team repository, or sign in with an
          account that has access to the workspace.
        </p>
        <ButtonLink
          className="mt-5"
          href={`${apiOrigin()}/api/v1/auth/github/install`}
        >
          Install GitHub App
        </ButtonLink>
        <a
          className="mt-3 inline-flex min-h-10 items-center text-sm text-[var(--primary)] underline underline-offset-2 sm:min-h-6"
          href={`${apiOrigin()}/api/v1/auth/github/login`}
        >
          Sign in again
        </a>
      </StatePanel>
    </>
  );
}
