import { FindingDetail } from "@/features/findings/FindingDetail";
export default async function FindingPage({
  params,
}: {
  params: Promise<{ findingId: string }>;
}): Promise<React.JSX.Element> {
  const { findingId } = await params;
  return <FindingDetail findingId={findingId} />;
}
