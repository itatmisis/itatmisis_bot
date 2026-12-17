/** One submission at a time, with a short cooldown for repeated scanner events. */
export function createCheckInGuard() {
  let pending = false;
  let lastToken = "";
  let lastAttempt = 0;
  const completed = new Set<string>();
  return {
    begin(token: string) {
      const now = Date.now();
      if (pending || completed.has(token) || (token === lastToken && now - lastAttempt < 1500)) return false;
      pending = true;
      lastToken = token;
      lastAttempt = now;
      return true;
    },
    finish(token: string, success: boolean) {
      pending = false;
      if (success) {
        completed.add(token);
        if (completed.size > 20) completed.delete(completed.values().next().value!);
      }
    },
  };
}

export function checkInErrorMessage(code?: string, status?: number): string {
  if (code === "qr_expired") return "Этот QR-код уже истёк. Отсканируйте новый код на экране организатора.";
  if (code === "session_unavailable" || code === "attendance_not_found") return "Чекин закрыт или недоступен. Обратитесь к организатору.";
  if (code === "attendance_revoked") return "Отметка была отменена. Для восстановления обратитесь к организатору.";
  if (code === "invalid_qr") return "Не удалось распознать код чекина. Отсканируйте QR на экране организатора ещё раз.";
  if (status === 401) return "Войдите в приложение снова и повторите сканирование.";
  if (status === 429) return "Слишком много попыток. Подождите немного и отсканируйте QR ещё раз.";
  return "Не удалось подтвердить чекин. Повторите сканирование: повторная отметка не создаст дубль.";
}
