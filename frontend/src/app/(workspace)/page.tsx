import type { Metadata } from "next";
import { DashboardView } from "@/features/dashboard/DashboardView";

export const metadata: Metadata = { title: "Overview" };

export default function HomePage(): React.JSX.Element {
  return <DashboardView />;
}
