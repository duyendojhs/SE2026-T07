export function Panel({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <section className="surface shell-border rounded-xl border p-6 sm:p-8">
      {children}
    </section>
  );
}
