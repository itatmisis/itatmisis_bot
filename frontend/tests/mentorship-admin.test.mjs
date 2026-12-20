import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import test from "node:test";
import vm from "node:vm";

const source = stripTypeScriptTypes(
  await readFile(new URL("../src/mentorshipAdmin.ts", import.meta.url), "utf8"),
).replace(/^export /gm, "");
const context = vm.createContext({ Intl, Date });
vm.runInContext(source, context);
const { mentorshipRequestDetails, formatMentorshipDateTime } = context;

const request = {
  id: 42,
  mentor_id: 9,
  mentor_name: "Анна Ментор",
  mentor_telegram_user_id: 200,
  mentor_telegram_username: "mentor",
  user_id: 100,
  user_name: "Иван Участник",
  user_username: "mentee",
  goal: "Нужна помощь\n" + "Подробности запроса. ".repeat(180),
  context: "Первая строка\nВторая строка",
  preferred_format: "Онлайн",
  status: "matching",
  admin_note: "Заметка координатора",
  manager_comment: "Внутренний комментарий\nПозвонить в пятницу",
  handled_by: 300,
  created_at: "2026-10-14T07:00:00+00:00",
  updated_at: "2026-10-14T10:00:00+00:00",
  stage_history_complete: true,
  stage_history: [
    { id: 1, from_status: null, to_status: "submitted", entered_at: "2026-10-14T07:00:00Z", exited_at: "2026-10-14T08:00:00Z" },
    { id: 2, from_status: "submitted", to_status: "matching", entered_at: "2026-10-14T08:00:00Z", exited_at: "2026-10-14T09:00:00Z" },
    { id: 3, from_status: "matching", to_status: "contacted", entered_at: "2026-10-14T09:00:00Z", exited_at: "2026-10-14T10:00:00Z" },
    { id: 4, from_status: "contacted", to_status: "matching", entered_at: "2026-10-14T10:00:00Z", exited_at: null },
  ],
};

test("full copy preserves long request, multiline context and both separate comments", () => {
  const details = mentorshipRequestDetails(request);
  for (const value of [request.goal, request.context, request.admin_note, request.manager_comment]) {
    assert.ok(details.includes(value));
  }
  assert.ok(details.includes("Комментарий менеджера:\n" + request.manager_comment));
  assert.ok(details.includes("Заметка координатора:\n" + request.admin_note));
  assert.ok(details.includes("Telegram участника: @mentee"));
  assert.ok(details.includes("Telegram ментора: @mentor"));
  assert.ok(details.includes("ID ответственного менеджера: 300"));
  assert.ok(!details.includes("История неполная"));
});

test("returning to a previous stage keeps both visits and each entry and exit", () => {
  const details = mentorshipRequestDetails(request);
  assert.ok(details.indexOf("2. Подбор") < details.indexOf("3. Контакт передан"));
  assert.ok(details.indexOf("3. Контакт передан") < details.indexOf("4. Подбор"));
  assert.match(details, /Выход: .*12:00:00/);
  assert.match(details, /Вход: .*13:00:00/);
  assert.ok(details.includes("Предыдущая стадия: Контакт передан"));
  assert.ok(details.includes("Выход: Еще на стадии"));
});

test("dates include seconds in Moscow time and legacy naive UTC dates agree with explicit offsets", () => {
  const formatted = formatMentorshipDateTime("2026-10-14T07:02:03Z");
  assert.match(formatted, /10:02:03 МСК \(UTC\+3\)$/);
  assert.equal(formatted, formatMentorshipDateTime("2026-10-14T07:02:03"));
  assert.equal(formatted, formatMentorshipDateTime("2026-10-14T10:02:03+03:00"));
  assert.equal(formatMentorshipDateTime("invalid"), "Время не указано");
});

test("old requests without history explicitly report missing history without inventing transitions", () => {
  const details = mentorshipRequestDetails({ ...request, stage_history: [], stage_history_complete: false });
  assert.ok(details.includes("История неполная"));
  assert.ok(details.includes("Переходы между стадиями пока не записаны"));
  assert.ok(!details.includes("Вход:"));
  assert.ok(!details.includes("Выход:"));
});

test("partial legacy history includes observed transitions while retaining the incomplete notice", () => {
  const details = mentorshipRequestDetails({ ...request, stage_history: request.stage_history.slice(3), stage_history_complete: false });
  assert.ok(details.includes("История неполная"));
  assert.ok(details.includes("1. Подбор"));
  assert.ok(!details.includes("2. Подбор"));
});

test("missing mentor and optional contacts are readable and usernames are never doubled", () => {
  const details = mentorshipRequestDetails({
    ...request,
    mentor_id: null,
    mentor_name: null,
    mentor_telegram_user_id: null,
    mentor_telegram_username: null,
    user_username: "@mentee",
    handled_by: null,
    manager_comment: "",
  });
  assert.ok(details.includes("Ментор: Не назначен"));
  assert.ok(details.includes("Telegram ментора: Не указан"));
  assert.ok(details.includes("Telegram участника: @mentee"));
  assert.ok(!details.includes("@@"));
  assert.ok(details.includes("Комментарий менеджера:\nНет комментария"));
});
