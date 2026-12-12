export function PageHeader({
  title,
  description,
}: {
  title: string;
  description: string;
}): React.JSX.Element {
  return (
    <div className="mb-8">
      <h1 className="text-3xl font-bold tracking-tight">{title}</h1>
      <p className="muted mt-3 max-w-2xl leading-relaxed">{description}</p>
    </div>
  );
}
