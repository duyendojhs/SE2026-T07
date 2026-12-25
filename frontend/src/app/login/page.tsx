import type { Metadata } from "next";
import { SignInView } from "@/features/sign-in/SignInView";
import { apiOrigin } from "@/shared/api/http";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage(): React.JSX.Element {
  return <SignInView loginUrl={`${apiOrigin()}/api/v1/auth/github/login`} />;
}
