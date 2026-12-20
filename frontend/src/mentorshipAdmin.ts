import type { AdminMentorshipRequest, MentorshipRequest } from "./types";

export const mentorshipStageLabels: Record<MentorshipRequest["status"], string> = {
  submitted: "Новая",
  matching: "Подбор",
  contacted: "Контакт передан",
  accepted: "В работе",
  completed: "Завершена",
  rejected: "Отклонена",
  withdrawn: "Отозвана",
};

const dateTimeFormatter = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

export function formatMentorshipDateTime(value: string): string {
  // Legacy API dates without an offset were stored as UTC.
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  const date = new Date(normalized);
  return Number.isNaN(date.getTime())
    ? "Время не указано"
    : `${dateTimeFormatter.format(date)} МСК (UTC+3)`;
}

export function mentorshipRequestDetails(item: AdminMentorshipRequest): string {
  const lines = [
    `Заявка № ${item.id}`,
    `Статус: ${mentorshipStageLabels[item.status]}`,
    `Создана: ${formatMentorshipDateTime(item.created_at)}`,
    `Обновлена: ${formatMentorshipDateTime(item.updated_at)}`,
    "",
    `Участник: ${item.user_name || "Имя не указано"}`,
    `Telegram участника: ${item.user_username ? `@${item.user_username.replace(/^@/, "")}` : "Не указан"}`,
    `Telegram ID участника: ${item.user_id}`,
    `Ментор: ${item.mentor_name || "Не назначен"}`,
    `ID карточки ментора: ${item.mentor_id ?? "Не указан"}`,
    `Telegram ментора: ${item.mentor_telegram_username ? `@${item.mentor_telegram_username.replace(/^@/, "")}` : "Не указан"}`,
    `Telegram ID ментора: ${item.mentor_telegram_user_id ?? "Не указан"}`,
    "",
    `Запрос:\n${item.goal}`,
    `Контекст:\n${item.context || "Не указан"}`,
    `Предпочтительный формат: ${item.preferred_format || "Не указан"}`,
    `Комментарий менеджера:\n${item.manager_comment || "Нет комментария"}`,
    `Заметка координатора:\n${item.admin_note || "Нет заметки"}`,
    `ID ответственного менеджера: ${item.handled_by ?? "Не указан"}`,
    "",
    "История стадий",
  ];
  if (!item.stage_history_complete) {
    lines.push("История неполная: ранние переходы между стадиями не записывались");
  }
  for (const [index, stage] of item.stage_history.entries()) {
    lines.push(
      `${index + 1}. ${mentorshipStageLabels[stage.to_status]}`,
      `   Предыдущая стадия: ${stage.from_status ? mentorshipStageLabels[stage.from_status] : "Нет"}`,
      `   Вход: ${formatMentorshipDateTime(stage.entered_at)}`,
      `   Выход: ${stage.exited_at ? formatMentorshipDateTime(stage.exited_at) : "Еще на стадии"}`,
    );
  }
  if (!item.stage_history.length) lines.push("Переходы между стадиями пока не записаны");
  return lines.join("\n");
}
