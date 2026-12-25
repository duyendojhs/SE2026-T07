/**
 * What a page shows while its data is on the way: the words for screen
 * readers, grey shapes for the eye. The shapes hold no text or numbers, so
 * nothing in them can be taken for data.
 */
export function Loading({
  label,
  className = "space-y-6",
  children,
}: {
  /** Left out where the page already announces that it is loading. */
  label?: string;
  className?: string;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <div>
      {label ? (
        <p role="status" className="sr-only">
          {label}
        </p>
      ) : null}
      <div aria-hidden="true" data-placeholder className={className}>
        {children}
      </div>
    </div>
  );
}

/** One grey bar or block; the class gives its size. */
export function Shape({
  className = "h-4",
}: {
  className?: string;
}): React.JSX.Element {
  return <div className={`rounded bg-[var(--surface-subtle)] ${className}`} />;
}

/** A card with a heading bar and a body block. */
export function CardShape({
  body = "h-24",
}: {
  body?: string;
}): React.JSX.Element {
  return (
    <div className="surface shell-border space-y-4 rounded-xl border p-4 sm:p-6">
      <Shape className="h-4 w-2/5" />
      <Shape className={body} />
    </div>
  );
}
