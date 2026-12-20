import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import test from "node:test";
import vm from "node:vm";

const source = stripTypeScriptTypes(
  await readFile(new URL("../src/studentHelpers.ts", import.meta.url), "utf8"),
).replace(/^export /gm, "");
const context = vm.createContext({ Date, Map, Set, Number, Array });
vm.runInContext(source, context);
const { filterOpportunitiesCourses, buildAppealOccurrenceOptions } = context;

const courses = [
  { id: 1, slug: "analytics", title: "Analytics", summary: "Аналитика данных и BI" },
  { id: 2, slug: "backend-go", title: "Backend Go", summary: "Микросервисы на Go" },
  { id: 3, slug: "ml-basics", title: "ML Основы", summary: "Введение в машинное обучение" },
];

test("opportunities search finds courses under both 'all' and 'courses' filters (#29)", () => {
  const inAll = filterOpportunitiesCourses(courses, "Analytics", undefined);
  assert.deepEqual(inAll.map((c) => c.slug), ["analytics"]);

  const inCourses = filterOpportunitiesCourses(courses, "analytics", "courses");
  assert.deepEqual(inCourses.map((c) => c.slug), ["analytics"]);

  const bySummary = filterOpportunitiesCourses(courses, "микросервисы", undefined);
  assert.deepEqual(bySummary.map((c) => c.slug), ["backend-go"]);

  const inClubs = filterOpportunitiesCourses(courses, "Analytics", "clubs");
  assert.equal(inClubs.length, 0);
});

test("opportunities course list returns all courses when query is empty", () => {
  assert.equal(filterOpportunitiesCourses(courses, "", undefined).length, 3);
  assert.equal(filterOpportunitiesCourses(courses, "   ", "courses").length, 3);
});

test("appeal occurrence options deduplicate across attended, planned, and catalog sorted newest first (#30)", () => {
  const options = buildAppealOccurrenceOptions({
    attended: [
      {
        title: "Занятие 3",
        series_title: "Backend Go",
        next_occurrence: { id: 101, starts_at: "2026-12-10T18:00:00+03:00", attended: true },
      },
    ],
    planned: [
      {
        title: "Занятие 3",
        series_title: "Backend Go",
        next_occurrence: { id: 101, starts_at: "2026-12-10T18:00:00+03:00" },
      },
      {
        title: "Воркшоп по продукту",
        next_occurrence: { id: 205, starts_at: "2026-12-18T19:00:00+03:00" },
      },
    ],
    catalog: [
      {
        title: "Открытие хакатона",
        next_occurrence: { id: 300, starts_at: "2026-12-15T12:00:00+03:00" },
      },
      {
        title: "Без занятия",
        next_occurrence: null,
      },
    ],
  });

  assert.deepEqual(options.map((o) => o.id), [205, 300, 101]);
  assert.equal(options[2].title, "Backend Go: Занятие 3");
  assert.equal(options[2].source, "attended");
});

test("appeal occurrence options include past missed occurrences and preserve source priority (#23)", () => {
  const options = buildAppealOccurrenceOptions({
    attended: [
      {
        title: "Занятие 3",
        series_title: "Backend Go",
        next_occurrence: { id: 101, starts_at: "2026-12-10T18:00:00+03:00", attended: true },
      },
    ],
    past: [
      {
        title: "Занятие 3",
        series_title: "Backend Go",
        next_occurrence: { id: 101, starts_at: "2026-12-10T18:00:00+03:00", attended: false },
      },
      {
        title: "Занятие 2",
        series_title: "Backend Go",
        next_occurrence: { id: 99, starts_at: "2026-12-03T18:00:00+03:00", attended: false },
      },
      {
        title: "Открытая лекция по ML",
        next_occurrence: { id: 150, starts_at: "2026-12-12T19:00:00+03:00", attended: false },
      },
    ],
    planned: [
      {
        title: "Открытая лекция по ML",
        next_occurrence: { id: 150, starts_at: "2026-12-12T19:00:00+03:00" },
      },
      {
        title: "Будущий митап",
        next_occurrence: { id: 210, starts_at: "2026-12-22T18:00:00+03:00" },
      },
    ],
  });

  assert.deepEqual(options.map((o) => o.id), [210, 150, 101, 99]);
  assert.equal(options[0].source, "planned");
  assert.equal(options[1].source, "past");
  assert.equal(options[1].title, "Открытая лекция по ML");
  assert.equal(options[2].source, "attended");
  assert.equal(options[3].source, "past");
  assert.equal(options[3].title, "Backend Go: Занятие 2");
});
