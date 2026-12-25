import { Card } from "./Card";

export function Panel({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  return <Card>{children}</Card>;
}
