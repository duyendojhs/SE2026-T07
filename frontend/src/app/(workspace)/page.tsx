import type { Metadata } from "next";
import { Overview } from "./Overview";

export const metadata: Metadata = { title: "Overview" };

export default function HomePage(): React.JSX.Element {
  return <Overview />;
}
