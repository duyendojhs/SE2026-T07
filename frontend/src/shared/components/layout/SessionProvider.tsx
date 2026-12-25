"use client";

import { usePathname } from "next/navigation";
import { SessionContext, useSessionRequest } from "@/shared/api/session";

/** One /me per page visit for the account button and the page. */
export function SessionProvider({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  const session = useSessionRequest(usePathname());
  return (
    <SessionContext.Provider value={session}>
      {children}
    </SessionContext.Provider>
  );
}
