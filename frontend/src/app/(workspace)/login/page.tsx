import type { Metadata } from "next";
import { apiOrigin } from "@/shared/api/http";
import { DemoLoginButton } from "@/shared/components/layout/DemoLoginButton";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { Panel } from "@/shared/components/ui/Panel";
import { ButtonLink } from "@/shared/components/ui/Button";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Sign in"
        description="Sign in with GitHub to open your team workspace. Only repository metadata is read."
      />
      <Panel>
        <p className="muted">
          GitHub Project Coach never stores source code, patches, diffs, or
          comment bodies. Sign-in uses the GitHub App; no personal access token
          is stored.
        </p>
        <ButtonLink
          className="mt-5"
          href={`${apiOrigin()}/api/v1/auth/github/login`}
        >
          Sign in with GitHub
        </ButtonLink>
        <DemoLoginButton />
      </Panel>
    </>
  );
}
