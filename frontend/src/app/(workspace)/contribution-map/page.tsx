import type { Metadata } from "next";
import { ContributionMapView } from "@/features/contribution-map/ContributionMapView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Contribution map" };

export default function ContributionMapPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Contribution map"
        description="Symmetric raw activity counts for members who opted in. No total, score, or ranking."
      />
      <ContributionMapView />
    </>
  );
}
