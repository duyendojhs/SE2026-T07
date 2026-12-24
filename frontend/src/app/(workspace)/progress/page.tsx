import type { Metadata } from "next";
import { ProgressView } from "@/features/progress/ProgressView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Progress" };

export default function ProgressPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Progress"
        description="Current four-week issue and PR throughput, milestone completion with issue counts, scope change, and an eight-week metadata-only Repo Replay."
      />
      <ProgressView />
    </>
  );
}
