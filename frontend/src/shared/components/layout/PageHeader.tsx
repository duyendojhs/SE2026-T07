import { AccountSlot } from "./AccountSlot";

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: React.ReactNode;
}): React.JSX.Element {
  return (
    <div className="mb-6">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="min-w-0 flex-1 text-2xl font-bold tracking-tight">
          {title}
        </h1>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {actions}
          <AccountSlot place="page" />
        </div>
      </div>
      <p className="muted mt-2 max-w-2xl leading-6">{description}</p>
    </div>
  );
}
