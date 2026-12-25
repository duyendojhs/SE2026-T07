import { ProductMark } from "./ProductMark";

// Decorative pictures in the idea of the product mark: commits that are joined.
// No text inside, nothing moves, and only the theme's colours are used.

/** One commit: a ring on a line. */
function Commit({ x, y, color }: { x: number; y: number; color: string }) {
  return <circle cx={x} cy={y} r="8" fill="var(--surface)" stroke={color} />;
}

function Drawing({
  name,
  viewBox,
  className,
  children,
}: {
  name: string;
  viewBox: string;
  className: string;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <svg
      aria-hidden="true"
      data-testid={name}
      viewBox={viewBox}
      className={className}
      fill="none"
      strokeWidth="4"
      strokeLinecap="round"
    >
      {children}
    </svg>
  );
}

const MAIN = "var(--primary)";
const TEAL = "var(--chart-2)";
const GREEN = "var(--success)";
const GREY = "var(--muted)";

// A branch: its line, its colour and its commits. It starts and ends on one.
const BRANCHES = [
  {
    color: TEAL,
    line: "M60 140C88 140 88 90 118 90H224C254 90 254 140 282 140",
    commits: [
      [140, 90],
      [196, 90],
    ],
  },
  {
    color: GREEN,
    line: "M140 90C166 90 166 40 194 40H262C294 40 294 140 326 140",
    commits: [
      [204, 40],
      [252, 40],
    ],
  },
  {
    color: GREY,
    line: "M104 140C130 140 130 186 156 186H212C242 186 252 140 282 140",
    commits: [
      [160, 186],
      [208, 186],
    ],
  },
  {
    color: MAIN,
    line: "M20 140H358C388 140 398 122 398 86",
    commits: [
      [20, 140],
      [60, 140],
      [104, 140],
      [282, 140],
      [326, 140],
    ],
  },
] as const;

/** Branches of a team's work that end in a tick. */
export function BranchDrawing({ className }: { className: string }) {
  return (
    <Drawing name="branch-drawing" viewBox="0 0 440 210" className={className}>
      {BRANCHES.map(({ color, line }) => (
        <path key={color} d={line} stroke={color} />
      ))}
      {BRANCHES.flatMap(({ color, commits }) =>
        commits.map(([x, y]) => (
          <Commit key={`${x},${y}`} x={x} y={y} color={color} />
        )),
      )}
      <circle cx="398" cy="62" r="26" fill={MAIN} />
      <path
        d="M386 63l8 8 16-17"
        stroke="white"
        strokeWidth="5"
        strokeLinejoin="round"
      />
    </Drawing>
  );
}

/** A repository on its way to the product. */
export function ConnectDrawing({ className }: { className: string }) {
  return (
    <div
      aria-hidden="true"
      data-testid="connect-drawing"
      className={`flex items-center gap-3 ${className}`}
    >
      <svg
        viewBox="0 0 80 80"
        className="size-[72px]"
        fill="none"
        strokeWidth="4"
        strokeLinecap="round"
      >
        <rect
          x="4"
          y="4"
          width="72"
          height="72"
          rx="14"
          fill="var(--surface)"
          stroke="var(--border)"
          strokeWidth="2"
        />
        <path
          d="M28 28V52M28 34C28 44 52 38 52 50"
          stroke="var(--foreground)"
        />
        <Commit x={28} y={24} color="var(--foreground)" />
        <Commit x={28} y={56} color="var(--foreground)" />
        <Commit x={52} y={54} color="var(--foreground)" />
      </svg>
      <svg viewBox="0 0 48 8" className="h-2 w-12">
        <path
          d="M4 4H44"
          stroke={MAIN}
          strokeWidth="4"
          strokeLinecap="round"
          strokeDasharray="1 9.2"
        />
      </svg>
      <ProductMark className="size-[72px]" />
    </div>
  );
}

/** A line of commits that runs out before it reaches anything. */
export function LostDrawing({ className }: { className: string }) {
  return (
    <Drawing name="lost-drawing" viewBox="0 0 240 104" className={className}>
      <path d="M16 78H112" stroke={MAIN} />
      <path
        d="M112 78C146 78 146 38 174 38"
        stroke={GREY}
        strokeDasharray="1 10"
      />
      {[16, 64, 112].map((x) => (
        <Commit key={x} x={x} y={78} color={MAIN} />
      ))}
      <circle
        cx="198"
        cy="36"
        r="24"
        fill="var(--surface)"
        stroke={GREY}
        strokeDasharray="6 8"
      />
      <path
        d="M190 30a8 8 0 1 1 11 7.4c-2 1-3 2.3-3 4.6"
        stroke="var(--foreground)"
      />
      <circle cx="198" cy="49" r="2.6" fill="var(--foreground)" />
    </Drawing>
  );
}
