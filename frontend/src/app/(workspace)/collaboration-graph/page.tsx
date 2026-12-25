import type { Metadata } from "next";
import { CollaborationGraphView } from "@/features/collaboration-graph/CollaborationGraphView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Collaboration graph" };

export default function CollaborationGraphPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Collaboration graph"
        description="See who reviews each other’s work and which modules rely on a single contributor."
      />
      <CollaborationGraphView />
    </>
  );
}
