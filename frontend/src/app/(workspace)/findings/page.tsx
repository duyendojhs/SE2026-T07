import { FindingsList } from "@/features/findings/FindingsList";
import { PageHeader } from "@/shared/components/layout/PageHeader";
export default function FindingsPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Findings"
        description="Team and module signals with evidence and follow-up actions."
      />
      <FindingsList />
    </>
  );
}
