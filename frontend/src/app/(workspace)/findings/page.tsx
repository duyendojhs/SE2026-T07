import { FindingsListView } from "@/features/findings/FindingsListView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export default function FindingsPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Findings"
        description="Explainable team-level findings with evidence links, suggested actions, and falsification notes."
      />
      <FindingsListView />
    </>
  );
}
