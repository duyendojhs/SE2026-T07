export function SegmentedControl<Value extends string>({
  label,
  options,
  value,
  onChange,
}: {
  /** Names the group for assistive technology. */
  label: string;
  options: readonly { value: Value; label: string }[];
  value: Value;
  onChange: (value: Value) => void;
}): React.JSX.Element {
  return (
    <div
      role="group"
      aria-label={label}
      className="inline-flex max-w-full flex-wrap gap-1 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] p-1"
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
          className="min-h-10 rounded-md px-3 text-sm font-medium transition-colors duration-150 hover:bg-[var(--surface-subtle)] aria-pressed:bg-[var(--primary)] aria-pressed:text-white sm:min-h-8"
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
