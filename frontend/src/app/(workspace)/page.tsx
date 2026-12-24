import type { Metadata } from "next";
import { DashboardView } from "@/features/dashboard/DashboardView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Overview" };

export default function HomePage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Overview"
        description="Team-level engineering signals, sample sizes, and the highest-priority findings."
      />
      <DashboardView />
    </>
  );
}
