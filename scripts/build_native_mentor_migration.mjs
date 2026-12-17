import fs from "node:fs/promises";
import path from "node:path";

const cacheDirectory = process.argv[2];
if (!cacheDirectory) {
  throw new Error("Usage: node scripts/build_native_mentor_migration.mjs <legacy-cache-directory>");
}

const specialties = {
  "dariush-piskevich": ["Backend", "Алгоритмы"],
  "danila-artamonov": ["Backend", "Golang"],
  "maksim-merzhanov": ["Backend", "Golang"],
  "peter-ibragimov": ["Backend", "Golang", "Python"],
  "daniil-kuznetsov": ["Backend"],
  "roman-merzlikin": ["БД", "Backend", "Распределённые системы"],
  "stanislav-kiselev": ["Робототехника", "Backend", "DevOps"],
  "artem-luchnoy": ["Fullstack"],
  "egor-tarasov": ["Fullstack", "Golang"],
  "darya-petrova": ["Data Analyst", "Product Analyst", "DS", "AI"],
  "nikita-krylov": ["Android", "Kotlin", "Compose"],
  "gennadiy-alheev": ["Mobile"],
  "ivan-pleshakov": ["AI"],
  "daniil-volkov": ["AI"],
  "nikolay-kalyazin": ["AI"],
  "daniil-strizhakov": ["AI"],
  "maksim-afanasev": ["AI", "NLP"],
  "arseniy-ivanov": ["AI"],
  "kirill-kireev": ["Frontend"],
  "timur-byazrov": ["Frontend"],
  "asya-diveha": ["Design"],
  "margarita-bolgar": ["Design"],
  "ekaterina-hammatova": ["Design"],
  "arseniy-koveshnikov": ["Design"],
  "aleksandr-surikov": ["Product Analyst"],
  "vadim-porvatov": ["Data Analyst"],
  "dmitriy-din": ["Fullstack", "TypeScript", "Python"],
  "egor-konovalov": ["Research", "Product Management", "AI"],
  "zahar-litvinchuk": ["iOS", "UIKit", "SwiftUI"],
  "aydar-abdykayymov": ["Frontend", "Vue", "React"]
};

const readData = async (file) => {
  const parsed = JSON.parse(await fs.readFile(file, "utf8"));
  return parsed.data ?? parsed;
};

const richSegments = (block) => block?.properties?.title ?? [];
const blockText = (block) => richSegments(block)
  .map((segment) => Array.isArray(segment) ? segment[0] ?? "" : "")
  .join("")
  .replace(/\r\n?/g, "\n")
  .trim();

const blockLinks = (block) => {
  const links = [];
  for (const segment of richSegments(block)) {
    const label = Array.isArray(segment) ? String(segment[0] ?? "").trim() : "";
    const decorations = Array.isArray(segment?.[1]) ? segment[1] : [];
    const href = decorations.find((item) => Array.isArray(item) && item[0] === "a")?.[1];
    if (typeof href === "string" && /^(https|tg):\/\//.test(href)) links.push({ label, url: href });
    if (/^https:\/\//.test(label)) links.push({ label: new URL(label).hostname, url: label });
  }
  return links;
};

const uniqueLinks = (links) => [...new Map(links.map((link) => [link.url, link])).values()];
const normalizeParagraphs = (values) => values.join("\n\n").replace(/\n{3,}/g, "\n\n").trim();

function extractMentor(slug, pageId, data, sortOrder) {
  const blocks = data.block ?? {};
  const rootEntry = Object.entries(blocks).find(([id]) => id.replaceAll("-", "") === pageId.replaceAll("-", ""));
  const root = rootEntry?.[1]?.value;
  if (!root) throw new Error(`Missing root block for ${slug}`);
  const profile = {
    slug,
    display_name: blockText(root),
    headline: specialties[slug].join(" · "),
    bio: [],
    work_experience: [],
    help_topics: [],
    audiences: [],
    formats: [],
    links: [],
    specialties: specialties[slug],
    sort_order: sortOrder,
    photo_url: `https://info.itatmisis.ru/mentor-photos/${slug}.${slug === "nikita-krylov" ? "png" : slug === "vadim-porvatov" ? "jpg" : "webp"}`
  };
  let section = null;
  for (const id of root.content ?? []) {
    const block = blocks[id]?.value;
    if (!block) continue;
    const text = blockText(block);
    if (!text && block.type !== "image") continue;
    if (/^Связаться\s/iu.test(text)) { section = null; continue; }
    if (/^О себе$/iu.test(text)) { section = "bio"; continue; }
    const workHeading = text.match(/^Опыт работы(?:\s*\((.+)\))?$/iu);
    if (workHeading) {
      section = "work_experience";
      if (workHeading[1]) profile.work_experience.push(workHeading[1]);
      continue;
    }
    if (/^С чем готов[а]? помочь$/iu.test(text)) { section = "help_topics"; continue; }
    if (/^Формат менторства$/iu.test(text)) { section = "formats"; continue; }
    if (/^С кем готов[а]? работать$/iu.test(text)) { section = "audiences"; continue; }
    if (/^Ссылки$/iu.test(text)) { section = "links"; continue; }
    if (section === "links") {
      profile.links.push(...blockLinks(block));
      continue;
    }
    if (section === "formats") {
      profile.formats.push(text);
      continue;
    }
    if (["bio", "work_experience", "help_topics", "audiences"].includes(section)) {
      const prefix = ["bulleted_list", "numbered_list"].includes(block.type) ? "• " : "";
      profile[section].push(`${prefix}${text}`);
    }
  }
  profile.bio = normalizeParagraphs(profile.bio);
  profile.work_experience = normalizeParagraphs(profile.work_experience);
  profile.help_topics = normalizeParagraphs(profile.help_topics);
  profile.audiences = normalizeParagraphs(profile.audiences);
  profile.formats = [...new Set(profile.formats.map((value) => value.trim()).filter(Boolean))];
  profile.links = uniqueLinks(profile.links).filter((link) => !link.url.includes("info.itatmisis.ru"));
  if (!profile.display_name || !profile.bio || !profile.work_experience || !profile.help_topics || profile.formats.length === 0) {
    throw new Error(`Incomplete profile extracted for ${slug}`);
  }
  return profile;
}

const index = await readData(path.join(cacheDirectory, "page_slug_index.json"));
const entries = Object.entries(index.pathToPageId)
  .filter(([route]) => route.startsWith("programma-mentorstva/"))
  .sort(([left], [right]) => left.localeCompare(right, "ru"));
const mentors = [];
for (const [route, pageId] of entries) {
  const slug = route.split("/").at(-1);
  if (!specialties[slug]) throw new Error(`Missing specialties for ${slug}`);
  const file = path.join(cacheDirectory, `page_${pageId}.json`);
  mentors.push(extractMentor(slug, pageId, await readData(file), 10 + mentors.length * 10));
}

const seed = JSON.stringify(mentors);
process.stdout.write(`-- Final one-time import from the retired legacy CMS snapshot. After this
-- migration PostgreSQL is the only content source for every mentor profile.
WITH seed AS (
    SELECT *
    FROM jsonb_to_recordset($mentor$${seed}$mentor$::jsonb) AS item(
        slug TEXT,
        display_name TEXT,
        headline TEXT,
        bio TEXT,
        work_experience TEXT,
        help_topics TEXT,
        audiences TEXT,
        specialties TEXT[],
        formats TEXT[],
        links JSONB,
        sort_order INTEGER,
        photo_url TEXT
    )
)
INSERT INTO mentors (
    community_id, slug, display_name, headline, bio, work_experience,
    help_topics, audiences, specialties, formats, links,
    availability_status, status, photo_url, source_url, sort_order,
    published_at
)
SELECT
    community.id, seed.slug, seed.display_name, seed.headline, seed.bio,
    seed.work_experience, seed.help_topics, seed.audiences, seed.specialties,
    seed.formats, seed.links, 'open', 'published', seed.photo_url, NULL,
    seed.sort_order, CURRENT_TIMESTAMP
FROM seed
JOIN communities AS community ON community.slug = 'itam'
ON CONFLICT (community_id, slug) DO UPDATE SET
    display_name = EXCLUDED.display_name,
    headline = EXCLUDED.headline,
    bio = EXCLUDED.bio,
    work_experience = EXCLUDED.work_experience,
    help_topics = EXCLUDED.help_topics,
    audiences = EXCLUDED.audiences,
    specialties = EXCLUDED.specialties,
    formats = EXCLUDED.formats,
    links = EXCLUDED.links,
    photo_url = EXCLUDED.photo_url,
    source_url = NULL,
    sort_order = EXCLUDED.sort_order,
    status = 'published',
    published_at = COALESCE(mentors.published_at, CURRENT_TIMESTAMP),
    updated_at = CURRENT_TIMESTAMP;

-- The imported source references are no longer needed and must not be used as
-- a fallback. The database backup made before deployment remains the recovery path.
DELETE FROM content_source_refs WHERE provider = 'notion';
`);
