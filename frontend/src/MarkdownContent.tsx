import { isValidElement, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

type MarkdownContentProps = {
  children: string;
  onOpenArticle?: (slug: string) => void;
  tableOfContents?: boolean;
};

type MarkdownHeading = {
  id: string;
  level: 2 | 3;
  title: string;
};

function headingText(value: ReactNode): string {
  if (typeof value === "string" || typeof value === "number")
    return String(value);
  if (Array.isArray(value)) return value.map(headingText).join("");
  if (isValidElement<{ children?: ReactNode }>(value))
    return headingText(value.props.children);
  return "";
}

function cleanMarkdownHeading(value: string): string {
  return value
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[*_`~]/g, "")
    .replace(/<[^>]+>/g, "")
    .replace(/\s+#+\s*$/, "")
    .trim();
}

function nextHeadingId(title: string, used: Map<string, number>): string {
  const base =
    title
      .toLocaleLowerCase("ru-RU")
      .normalize("NFKD")
      .replace(/[^\p{Letter}\p{Number}]+/gu, "-")
      .replace(/^-+|-+$/g, "") || "section";
  const count = (used.get(base) || 0) + 1;
  used.set(base, count);
  return count === 1 ? base : `${base}-${count}`;
}

export function extractMarkdownHeadings(markdown: string): MarkdownHeading[] {
  const used = new Map<string, number>();
  return markdown
    .split("\n")
    .map((line) => line.match(/^(#{2,3})\s+(.+?)\s*$/))
    .filter((match): match is RegExpMatchArray => Boolean(match))
    .map((match) => {
      const title = cleanMarkdownHeading(match[2]);
      return {
        id: nextHeadingId(title, used),
        level: match[1].length as 2 | 3,
        title,
      };
    })
    .filter((heading) => Boolean(heading.title));
}

export function MarkdownContent({
  children,
  onOpenArticle,
  tableOfContents = false,
}: MarkdownContentProps) {
  const renderedIds = new Map<string, number>();
  const headings = tableOfContents ? extractMarkdownHeadings(children) : [];
  const components: Components = {
    a: ({ href, children: label }) => {
      const internalMatch = href?.match(/^\/knowledge\/([a-z0-9-]+)$/);
      if (internalMatch && onOpenArticle) {
        return (
          <button
            className="markdown-internal-link"
            onClick={() => onOpenArticle(internalMatch[1])}
            type="button"
          >
            {label}
          </button>
        );
      }
      return (
        <a href={href} rel="noopener noreferrer" target="_blank">
          {label}
        </a>
      );
    },
    img: ({ alt, src }) => (
      <img alt={alt || "Иллюстрация"} decoding="async" loading="lazy" src={src} />
    ),
    table: ({ children: tableChildren }) => (
      <div className="markdown-table-wrap">
        <table>{tableChildren}</table>
      </div>
    ),
    h2: ({ children: headingChildren }) => {
      const id = nextHeadingId(headingText(headingChildren), renderedIds);
      return <h2 id={id}>{headingChildren}</h2>;
    },
    h3: ({ children: headingChildren }) => {
      const id = nextHeadingId(headingText(headingChildren), renderedIds);
      return <h3 id={id}>{headingChildren}</h3>;
    },
  };

  return (
    <>
      {headings.length > 1 && (
        <nav className="article-toc" aria-label="Содержание статьи">
          <strong>Содержание</strong>
          <ol>
            {headings.map((heading) => (
              <li
                className={`article-toc__item article-toc__item--level-${heading.level}`}
                key={heading.id}
              >
                <a
                  href={`#${heading.id}`}
                  onClick={(event) => {
                    const target = document.getElementById(heading.id);
                    if (!target) return;
                    event.preventDefault();
                    target.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                >
                  {heading.title}
                </a>
              </li>
            ))}
          </ol>
        </nav>
      )}
      <div className="article-markdown">
        <ReactMarkdown
          components={components}
          remarkPlugins={[remarkGfm]}
          skipHtml
        >
          {children}
        </ReactMarkdown>
      </div>
    </>
  );
}
