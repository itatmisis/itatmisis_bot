export interface SearchableCourse {
  id: number;
  slug: string;
  title: string;
  summary?: string | null;
}

export interface SearchableArticle {
  id: number;
  section_slug: string;
  title: string;
  summary: string;
}

export interface AppealOccurrenceCandidate {
  id: number;
  title: string;
  startsAt: string;
  source: "attended" | "past" | "planned" | "catalog";
}

export interface EventWithOccurrence {
  title: string;
  series_title?: string | null;
  next_occurrence: {
    id: number;
    starts_at: string;
    attended?: boolean;
  } | null;
}

export function filterOpportunitiesCourses<T extends SearchableCourse>(
  courseSeries: readonly T[],
  query: string,
  section?: string,
): T[] {
  if (section && section !== "courses") return [];
  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  if (!normalizedQuery) return [...courseSeries];
  return courseSeries.filter((course) =>
    `${course.title} ${course.summary || ""} ${course.slug}`
      .toLocaleLowerCase("ru-RU")
      .includes(normalizedQuery),
  );
}

export function buildAppealOccurrenceOptions(sources: {
  attended?: readonly EventWithOccurrence[];
  past?: readonly EventWithOccurrence[];
  planned?: readonly EventWithOccurrence[];
  catalog?: readonly EventWithOccurrence[];
}): AppealOccurrenceCandidate[] {
  const byId = new Map<number, AppealOccurrenceCandidate>();
  const add = (
    items: readonly EventWithOccurrence[] | undefined,
    source: AppealOccurrenceCandidate["source"],
  ) => {
    if (!items) return;
    for (const event of items) {
      const occ = event.next_occurrence;
      if (!occ || !Number.isInteger(occ.id) || occ.id <= 0) continue;
      if (byId.has(occ.id)) continue;
      const baseTitle = event.series_title
        ? `${event.series_title}: ${event.title}`
        : event.title;
      byId.set(occ.id, {
        id: occ.id,
        title: baseTitle,
        startsAt: occ.starts_at,
        source,
      });
    }
  };
  add(sources.attended, "attended");
  add(sources.past, "past");
  add(sources.planned, "planned");
  add(sources.catalog, "catalog");
  return Array.from(byId.values()).sort(
    (left, right) =>
      new Date(right.startsAt).getTime() - new Date(left.startsAt).getTime(),
  );
}
