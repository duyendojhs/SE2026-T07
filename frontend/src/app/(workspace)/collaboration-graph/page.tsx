import type { Metadata } from "next";
import { CollaborationGraphView } from "@/features/collaboration-graph/CollaborationGraphView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Collaboration graph" };

export default function CollaborationGraphPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Collaboration graph"
        description="Consented member and module relationships with single-touch readiness highlighting. No personal scores, rankings, or centrality below 6 members."
      />
      <CollaborationGraphView />
    </>
  );
}
