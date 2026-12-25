import type { Metadata } from "next";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Finding detail" };

export default async function FindingDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}): Promise<React.JSX.Element> {
  const { id } = await params;
  return (
    <>
      <PageHeader
        title="Finding detail"
        description="Why this finding exists, which facts support it, and when it no longer applies."
      />
      <FindingDetailView findingId={id} />
    </>
  );
}
