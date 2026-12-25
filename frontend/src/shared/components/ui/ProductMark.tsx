const RINGS = [
  [138, 282],
  [240, 383],
  [409, 181],
];

/** The product mark. Decorative: the product name stays beside it as text. */
export function ProductMark({ className }: { className: string }) {
  return (
    <svg
      aria-hidden="true"
      className={`shrink-0 ${className}`}
      data-testid="product-mark"
      viewBox="3 3 542 542"
    >
      <rect
        x="3"
        y="3"
        width="542"
        height="542"
        rx="125"
        fill="var(--primary)"
      />
      <path
        d="M138 282 240 383 409 181"
        fill="none"
        stroke="white"
        strokeWidth="42"
      />
      {RINGS.map(([cx, cy]) => (
        <circle
          key={cx}
          cx={cx}
          cy={cy}
          r="46.5"
          fill="var(--primary)"
          stroke="white"
          strokeWidth="33"
        />
      ))}
    </svg>
  );
}
