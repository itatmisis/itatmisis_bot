export const achievementLimits = {
  name: 200, educational_group: 100, email: 254, result: 2000,
  description: 15000, role: 1000, team: 300, track: 300, artifact_text: 15000,
} as const;

const fieldLabels: Record<string, string> = {
  name: 'ФИО полностью', educational_group: 'Учебная группа', email: 'Электронная почта',
  result: 'Место / результат', description: 'Расскажите о достижении', role: 'Ваша роль и личный вклад',
  team: 'Команда', track: 'Трек / номинация', artifact_text: 'Ссылки и пояснения к решению',
  artifacts: 'Ссылки на решение', website: 'Сайт соревнования', teacher: 'ФИО преподавателя',
  file_ids: 'Подтверждающие материалы', file_categories: 'Категории файлов',
  evidence: 'Пояснение', reason: 'Причина', changes: 'Что нужно изменить',
};

export function textLength(value: string): number { return Array.from(value).length; }

export function achievementLengthError(data: Record<string, unknown>): string {
  if (Array.isArray(data.file_ids) && data.file_ids.length > 20) return 'К заявке можно прикрепить до 20 файлов. Уберите лишние и повторите действие.';
  if (Array.isArray(data.artifacts) && data.artifacts.length > 15) return 'Можно добавить до 15 ссылок на решение. Уберите лишние и повторите действие.';
  for (const [field, limit] of Object.entries(achievementLimits)) {
    const value = data[field];
    if (typeof value === 'string' && textLength(value.trim()) > limit) {
      return `В поле «${fieldLabels[field]}» — не более ${limit} символов.`;
    }
  }
  return '';
}

export function validationMessage(detail: unknown): string {
  if (typeof detail === 'string') return /[а-яё]/i.test(detail) ? detail : '';
  if (!Array.isArray(detail)) return '';
  return detail.map(error => {
    const field = Array.isArray(error?.loc) ? [...error.loc].reverse().find(key => typeof key === 'string' && fieldLabels[key]) : undefined;
    const label = field ? fieldLabels[field] : '';
    if (error?.type === 'too_long' && field === 'file_ids') return 'К заявке можно прикрепить до 20 файлов. Уберите лишние и повторите действие.';
    if (error?.type === 'too_long' && field === 'artifacts') return 'Можно добавить до 15 ссылок на решение. Уберите лишние и повторите действие.';
    if (error?.type === 'string_too_long' && typeof error?.ctx?.max_length === 'number') {
      return `${label ? `В поле «${label}»` : 'В этом поле'} — не более ${error.ctx.max_length} символов.`;
    }
    const message = typeof error?.msg === 'string' ? error.msg.replace(/^Value error, /, '') : 'Проверьте значение поля';
    const hint = /[а-яё]/i.test(message) ? message : 'Проверьте значение поля';
    return label ? `«${label}». ${hint}` : hint;
  }).join('; ');
}

export function requestError(status: number, detail: unknown, upload: boolean): string {
  if (status === 401) return 'Сеанс завершён. Откройте приложение заново и войдите в свой аккаунт.';
  if (status === 429) return 'Слишком много запросов. Подождите минуту и попробуйте ещё раз.';
  if (status >= 500 || status === 408) return upload
    ? 'Сервер не подтвердил загрузку файла. Повторите загрузку через минуту.'
    : 'Сервер не ответил на запрос. Проверьте, сохранились ли изменения, прежде чем повторить действие.';
  if (status === 413 && upload) return 'Файл больше 20 МБ. Уменьшите его размер и выберите файл заново.';
  const reason = validationMessage(detail);
  if (reason) return reason;
  if (status === 403) return 'Недостаточно прав. Проверьте, под каким аккаунтом вы вошли.';
  if (status === 404) return 'Данные не найдены. Обновите страницу и попробуйте ещё раз.';
  if (status === 409) return 'Данные изменились. Скопируйте свои правки и откройте страницу заново.';
  if (upload) return 'Не удалось загрузить файл. Выберите PDF, JPEG, PNG или WebP до 20 МБ и повторите загрузку.';
  return 'Не удалось выполнить действие. Проверьте введённые данные и попробуйте ещё раз.';
}
