import type { Metadata } from "next";
import { WeeklySummaryView } from "@/features/weekly-summary/WeeklySummaryView";

export const metadata: Metadata = { title: "Weekly summary" };

export default function WeeklySummaryPage(): React.JSX.Element {
  return <WeeklySummaryView />;
}
