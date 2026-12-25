"use client";

import { usePathname } from "next/navigation";
import { SessionContext, useSessionRequest } from "@/shared/api/session";
import { SignOutContext, useSignOutState } from "./Account";

/** One /me per page visit for the account button and the page. */
export function SessionProvider({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  const session = useSessionRequest(usePathname());
  const signOut = useSignOutState();
  return (
    <SessionContext.Provider value={session}>
      <SignOutContext.Provider value={signOut}>
        {children}
      </SignOutContext.Provider>
    </SessionContext.Provider>
  );
}
