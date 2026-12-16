import { ProgressView } from "@/features/progress/ProgressView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export default function ProgressPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Progress"
        description="Four-week issue and PR throughput, milestone completion with issue counts, and scope change."
      />
      <ProgressView />
    </>
  );
}
