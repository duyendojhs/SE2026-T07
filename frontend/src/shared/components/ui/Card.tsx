export function Card({
  className = "",
  ...props
}: React.HTMLAttributes<HTMLElement>): React.JSX.Element {
  return (
    <section
      {...props}
      className={`surface shell-border rounded-xl border p-5 sm:p-6 ${className}`}
    />
  );
}
