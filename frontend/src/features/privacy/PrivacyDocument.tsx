function inline(text: string): string {
  return text.replace(/`([^`]+)`/g, "$1").replace(/\*\*([^*]+)\*\*/g, "$1");
}

/** Minimal Markdown renderer for the committed privacy statement. */
export function PrivacyDocument({
  markdown,
}: {
  markdown: string;
}): React.JSX.Element {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let bullets: string[] = [];
  let paragraph: string[] = [];

  const flushBullets = (): void => {
    if (bullets.length === 0) return;
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="list-disc space-y-1 pl-6">
        {bullets.map((item, index) => (
          <li key={index}>{inline(item)}</li>
        ))}
      </ul>,
    );
    bullets = [];
  };
  const flushParagraph = (): void => {
    if (paragraph.length === 0) return;
    blocks.push(
      <p key={`p-${blocks.length}`} className="leading-relaxed">
        {inline(paragraph.join(" "))}
      </p>,
    );
    paragraph = [];
  };

  for (const raw of lines) {
    const line = raw.trim();
    if (line.length === 0) {
      flushBullets();
      flushParagraph();
      continue;
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (heading) {
      flushBullets();
      flushParagraph();
      const level = heading[1].length;
      const text = inline(heading[2]);
      if (level <= 2) {
        blocks.push(
          <h2 key={`h-${blocks.length}`} className="mt-6 text-xl font-semibold">
            {text}
          </h2>,
        );
      } else {
        blocks.push(
          <h3 key={`h-${blocks.length}`} className="mt-4 text-lg font-semibold">
            {text}
          </h3>,
        );
      }
      continue;
    }
    if (line.startsWith("- ")) {
      flushParagraph();
      bullets.push(line.slice(2));
      continue;
    }
    flushBullets();
    paragraph.push(line);
  }
  flushBullets();
  flushParagraph();

  return <div className="space-y-3 text-sm sm:text-base">{blocks}</div>;
}
