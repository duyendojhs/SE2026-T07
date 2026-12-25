import type { Metadata } from "next";
import { ProgressView } from "@/features/progress/ProgressView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Progress" };

export default function ProgressPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Progress"
        description="Milestone burn-up, forecast ranges and weekly throughput."
      />
      <ProgressView />
    </>
  );
}
