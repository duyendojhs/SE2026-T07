import type { Metadata } from "next";
import { ContributionMapView } from "@/features/contribution-map/ContributionMapView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Contribution map" };

export default function ContributionMapPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Contribution map"
        description="Pull requests opened, reviews, issues closed and commits on record for members who opted in. Listed A–Z, without totals or rankings."
      />
      <ContributionMapView />
    </>
  );
}
