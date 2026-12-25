// Sets a long block of the statement as several paragraphs of whole sentences.
// Only where the paragraphs break changes: joined with a space they are the
// block again, so not one word moves.

const LONG = 500;
const ENOUGH = 300;
const SHORT_END = 200;
const ABBREVIATION = /\b(?:e\.g|i\.e|etc|vs|cf|approx|no)\.$/i;
// Code, links and bold text are read as one piece each.
const PIECE = /`[^`]+`|\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*/y;

const length = (text: string): number =>
  text.replace(/\]\([^)]+\)/g, "").replace(/`|\*\*|\[/g, "").length;

function sentences(text: string): string[] {
  const found: string[] = [];
  let start = 0;
  let depth = 0;
  for (let i = 0; i < text.length; i += 1) {
    PIECE.lastIndex = i;
    const piece = PIECE.exec(text);
    if (piece) {
      i = PIECE.lastIndex - 1;
    } else if (text[i] === "(" || text[i] === "[") {
      depth += 1;
    } else if (text[i] === ")" || text[i] === "]") {
      depth = Math.max(0, depth - 1);
    } else if (
      depth === 0 &&
      text[i] === " " &&
      /[.!?]\)?$/.test(text.slice(start, i)) &&
      !ABBREVIATION.test(text.slice(start, i)) &&
      /^(?:[A-Z`[]|\*\*)/.test(text.slice(i + 1))
    ) {
      found.push(text.slice(start, i));
      start = i + 1;
    }
  }
  found.push(text.slice(start));
  return found;
}

export function splitParagraphs(text: string): string[] {
  if (length(text) <= LONG) return [text];
  const parts: string[] = [];
  let part = "";
  for (const sentence of sentences(text)) {
    const full =
      length(part) >= ENOUGH && length(part) + length(sentence) >= LONG;
    // A bold label opens what it names.
    if (part && (full || sentence.startsWith("**"))) {
      parts.push(part);
      part = sentence;
    } else {
      part = part ? `${part} ${sentence}` : sentence;
    }
  }
  const before = parts.at(-1);
  if (
    before &&
    !part.startsWith("**") &&
    length(part) < SHORT_END &&
    length(before) + length(part) < LONG + 100
  ) {
    parts[parts.length - 1] = `${before} ${part}`;
  } else {
    parts.push(part);
  }
  return parts;
}
