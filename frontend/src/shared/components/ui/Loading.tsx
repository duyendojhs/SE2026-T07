/**
 * What a page shows while its data is on the way: the words for screen
 * readers, grey shapes that pulse slowly for the eye. With reduced motion the
 * shapes stand still and the words are written over them, so that a still grey
 * page is not taken for an empty one. The words come from CSS and lie on top,
 * so they are not read twice and move nothing.
 */
export function Loading({
  label,
  announce = true,
  className = "space-y-6",
  children,
}: {
  label: string;
  /** False where the page already announces that it is loading. */
  announce?: boolean;
  className?: string;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <div>
      {announce ? (
        <p role="status" className="sr-only">
          {label}
        </p>
      ) : null}
      <div
        aria-hidden="true"
        data-placeholder
        data-words={label}
        className={`relative motion-safe:animate-pulse motion-reduce:before:absolute motion-reduce:before:left-1/2 motion-reduce:before:top-2 motion-reduce:before:z-10 motion-reduce:before:-translate-x-1/2 motion-reduce:before:whitespace-nowrap motion-reduce:before:rounded motion-reduce:before:border motion-reduce:before:border-[var(--border)] motion-reduce:before:bg-[var(--surface)] motion-reduce:before:px-3 motion-reduce:before:py-1 motion-reduce:before:text-sm motion-reduce:before:text-[var(--muted)] motion-reduce:before:content-[attr(data-words)] ${className}`}
      >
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
