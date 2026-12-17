import fs from "node:fs/promises";
import path from "node:path";

const inputDirectory = process.argv[2];
if (!inputDirectory) {
  throw new Error("Usage: node scripts/extract_notion_showcase.mjs <snapshot-directory>");
}

const sourcePages = [
  { file: "programma-mentorstva", catalogVisible: true },
  { file: "gde-nas-nayti", catalogVisible: true },
  { file: "baza-znaniy-hakaton-kluba", catalogVisible: true },
  { file: "podderzhka-na-sorevnovaniyah", catalogVisible: true },
  { file: "vyezdnye-poezdki", catalogVisible: true },
  { file: "perezachet-predmetov", catalogVisible: true },
  { file: "kovorking-itam", catalogVisible: true },
  { file: "obrazovanie", catalogVisible: true },
  { file: "meropriyatiya", catalogVisible: true },
  { file: "podbor-komandy", catalogVisible: true },
  { file: "trebovaniya-k-readme", catalogVisible: false }
];

const escapeMarkdown = (value) =>
  value
    .replaceAll("\\", "\\\\")
    .replace(/([`*_[\]<>])/g, "\\$1")
    .replace(/\r\n?/g, "\n");

function normalizeHref(rawHref, knownPaths) {
  if (!rawHref) return undefined;
  try {
    const url = new URL(rawHref, "https://info.itatmisis.ru");
    if (["info.itatmisis.ru", "www.info.itatmisis.ru"].includes(url.hostname)) {
      const cleanPath = decodeURIComponent(url.pathname).replace(/^\/+|\/+$/g, "");
      const legacyNativeTargets = {
        "068fa05c963949048ea24ad0034564c5": "/knowledge/podbor-komandy",
        "173a92b1cd644680bf9f1d96c5f17414": url.hash === "#d7742e33b6f04935b0bd5e0a04252cef"
          ? "/knowledge/gde-nas-nayti"
          : "/knowledge/podbor-komandy",
        "0137af6ee8fe442fb683aa8ac3a9943d": "https://t.me/Daniil_Y"
      };
      if (legacyNativeTargets[cleanPath]) return legacyNativeTargets[cleanPath];
      if (cleanPath === "488507cb3c944beba6e00f5fa3bcbfa8") return undefined;
      const matchedPath = knownPaths.find(
        (candidate) => candidate === cleanPath || cleanPath.endsWith(`/${candidate}`)
      );
      if (matchedPath) return `/knowledge/${matchedPath.split("/").at(-1)}`;
    }
    if (["http:", "https:", "tg:"].includes(url.protocol)) return url.href;
  } catch {
    if (rawHref.startsWith("/knowledge/")) return rawHref;
  }
  return undefined;
}

function renderRichText(property, knownPaths) {
  if (!Array.isArray(property)) return "";
  return property
    .map((segment) => {
      if (!Array.isArray(segment) || typeof segment[0] !== "string") return "";
      let value = escapeMarkdown(segment[0]);
      const decorations = Array.isArray(segment[1]) ? segment[1] : [];
      const link = decorations.find((item) => Array.isArray(item) && item[0] === "a");
      const href = normalizeHref(link?.[1], knownPaths);
      if (decorations.some((item) => item?.[0] === "c")) value = `\`${value}\``;
      if (decorations.some((item) => item?.[0] === "b")) value = `**${value}**`;
      if (decorations.some((item) => item?.[0] === "i")) value = `*${value}*`;
      if (decorations.some((item) => item?.[0] === "s")) value = `~~${value}~~`;
      if (href) value = `[${value}](${href})`;
      return value;
    })
    .join("")
    .trim();
}

function attachmentId(source) {
  const attachment = source?.match(/^attachment:([0-9a-f-]{36}):/i);
  if (attachment) return attachment[1];
  try {
    const decoded = decodeURIComponent(new URL(source).pathname);
    const matches = decoded.match(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi);
    return matches?.at(-1);
  } catch {
    return undefined;
  }
}

function createRenderer(snapshot, slug, knownPaths, catalogVisible) {
  const blocks = snapshot.recordMap?.block ?? {};
  const pagePathMap = snapshot.pagePathMap ?? {};
  let imageIndex = 0;
  const assets = [];

  const blockValue = (id) => blocks[id]?.value;
  const title = (block) => renderRichText(block?.properties?.title, knownPaths);

  function renderChildren(block, depth = 0) {
    const children = Array.isArray(block?.content) ? block.content : [];
    return renderSequence(children, depth);
  }

  function renderTable(block) {
    const columns = Array.isArray(block?.format?.table_block_column_order)
      ? block.format.table_block_column_order
      : [];
    const rows = (block.content ?? [])
      .map((id) => blockValue(id))
      .filter((row) => row?.type === "table_row")
      .map((row) => columns.map((column) => renderRichText(row.properties?.[column], knownPaths)));
    if (!rows.length || !columns.length) return "";
    const widths = columns.map((_, index) => Math.max(3, ...rows.map((row) => row[index]?.length ?? 0)));
    const header = rows.shift();
    return [
      `| ${header.map((cell, index) => cell || `Колонка ${index + 1}`).join(" | ")} |`,
      `| ${widths.map(() => "---").join(" | ")} |`,
      ...rows.map((row) => `| ${row.map((cell) => cell.replaceAll("|", "\\|")).join(" | ")} |`)
    ].join("\n");
  }

  function renderBlock(block, depth = 0) {
    if (!block?.type) return "";
    const text = title(block);
    const nested = renderChildren(block, depth + 1);
    switch (block.type) {
      case "text":
        return [text, nested].filter(Boolean).join("\n\n");
      case "header":
        return `## ${text}${nested ? `\n\n${nested}` : ""}`;
      case "sub_header":
        return `### ${text}${nested ? `\n\n${nested}` : ""}`;
      case "sub_sub_header":
      case "header_4":
      case "toggle":
        return `#### ${text}${nested ? `\n\n${nested}` : ""}`;
      case "bulleted_list":
        return `${"  ".repeat(depth)}- ${text}${nested ? `\n${nested}` : ""}`;
      case "numbered_list":
        return `${"  ".repeat(depth)}1. ${text}${nested ? `\n${nested}` : ""}`;
      case "quote":
        return [text, nested].filter(Boolean).join("\n").split("\n").map((line) => `> ${line}`).join("\n");
      case "callout": {
        const icon = typeof block.format?.page_icon === "string" ? `${block.format.page_icon} ` : "";
        return [`${icon}${text}`, nested].filter(Boolean).join("\n").split("\n").map((line) => `> ${line}`).join("\n");
      }
      case "divider":
        return "---";
      case "column_list":
      case "column":
        return nested;
      case "table":
        return renderTable(block);
      case "image": {
        const source = block.properties?.source?.[0]?.[0] ?? block.format?.display_source;
        const assetId = attachmentId(source);
        if (!assetId) return "";
        imageIndex += 1;
        const targetName = `${slug}-${imageIndex}.webp`;
        assets.push({ assetId, targetName });
        const alt = escapeMarkdown(block.properties?.title?.[0]?.[0] ?? "Иллюстрация");
        return `![${alt}](https://info.itatmisis.ru/showcase-assets/${targetName})`;
      }
      case "page": {
        const pagePath = Object.entries(pagePathMap).find(([id]) => id.replaceAll("-", "") === block.id?.replaceAll("-", ""))?.[1];
        if (!pagePath || pagePath === slug) return "";
        return `**[${text || "Открыть материал"}](/knowledge/${pagePath.split("/").at(-1)})**`;
      }
      case "collection_view":
      case "collection_view_page":
        return "";
      default:
        return [text, nested].filter(Boolean).join("\n\n");
    }
  }

  function renderSequence(ids, depth = 0) {
    const pieces = [];
    for (const id of ids) {
      const block = blockValue(id);
      const rendered = renderBlock(block, depth);
      if (rendered.trim()) pieces.push(rendered.trim());
    }
    return pieces.join("\n\n");
  }

  const root = blockValue(snapshot.pageId);
  const rootChildren = Array.isArray(root?.content) ? root.content : [];
  const first = blockValue(rootChildren[0]);
  let coverImageUrl = null;
  let bodyChildren = rootChildren;
  if (first?.type === "image") {
    const source = first.properties?.source?.[0]?.[0] ?? first.format?.display_source;
    const assetId = attachmentId(source);
    if (assetId) {
      const targetName = `${slug}.webp`;
      assets.push({ assetId, targetName });
      coverImageUrl = `https://info.itatmisis.ru/showcase-assets/${targetName}`;
      bodyChildren = rootChildren.slice(1);
    }
  }

  return {
    slug,
    title: title(root),
    body: renderSequence(bodyChildren).replace(/\n{3,}/g, "\n\n").trim(),
    coverImageUrl,
    catalogVisible,
    assets
  };
}

const snapshots = [];
for (const sourcePage of sourcePages) {
  snapshots.push({
    catalogVisible: sourcePage.catalogVisible,
    snapshot: JSON.parse(await fs.readFile(path.join(inputDirectory, `${sourcePage.file}.json`), "utf8"))
  });
}
const knownPaths = [...new Set(snapshots.flatMap(({ snapshot }) => Object.values(snapshot.pagePathMap ?? {})))];
const articles = snapshots.map(({ snapshot, catalogVisible }) =>
  createRenderer(
    snapshot,
    snapshot.slugPath.split("/").at(-1),
    knownPaths,
    catalogVisible
  )
);

process.stdout.write(`${JSON.stringify({ articles }, null, 2)}\n`);
