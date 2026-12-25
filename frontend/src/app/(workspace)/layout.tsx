import { AppShell } from "@/shared/components/layout/AppShell";
export default function WorkspaceLayout({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  return <AppShell gateHome>{children}</AppShell>;
}
