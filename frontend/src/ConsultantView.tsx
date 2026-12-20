import { useEffect, useState } from "react";

import { adminApi as api } from "./admin/api";
import type { ConsultantDashboard } from "./types";
import { LoadingState, SectionHeading } from "./ui";

const weekFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

function formatWeek(week: string): string {
  return weekFormat.format(new Date(week));
}

export function ConsultantView() {
  const [dashboard, setDashboard] = useState<ConsultantDashboard>();
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void api.consultantDashboard(controller.signal).then((data) => {
      if (!controller.signal.aborted) setDashboard(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, []);

  return <div className="admin-content">
    <SectionHeading title="Кабинет внешнего консультанта" caption="Последние четыре полные недели · московское время" />
    {error && <p className="form-message error-text" role="alert">Не удалось загрузить сводку.</p>}
    {!error && !dashboard && <LoadingState label="Загружаем сводку…" />}
    {dashboard && <>
      <section aria-label="Аналитика" className="event-admin-section">
        <h2>Аналитика</h2>
        <p className="inline-hint">Показатели видны для недель и каналов с 10 и более активными пользователями.</p>
        {dashboard.usage.length ? <div className="admin-list">
          {dashboard.usage.map((row) => <article className="admin-row" key={row.week + row.surface}>
            <div>
              <strong>{row.surface === "bot" ? "Telegram-бот" : "Mini App"}</strong>
              <small>Неделя с {formatWeek(row.week)}</small>
              <p>Активных пользователей — {row.active_users} · Действий — {row.actions}</p>
            </div>
          </article>)}
        </div> : <p>За этот период нет групп с достаточным числом пользователей.</p>}
      </section>
      <section aria-label="Журнал технических сбоев" className="event-admin-section">
        <h2>Журнал технических сбоев</h2>
        <p className="inline-hint">Недельная сводка по категориям с пятью и более сбоями.</p>
        {dashboard.incidents.length ? <div className="admin-list">
          {dashboard.incidents.map((row) => <article className="admin-row" key={row.week + row.category}>
            <div>
              <strong>{row.category === "deliveries" ? "Доставка рассылок" : "Фоновые задачи"}</strong>
              <small>Неделя с {formatWeek(row.week)}</small>
              <p>Сбоев — {row.failures}</p>
            </div>
          </article>)}
        </div> : <p>За этот период нет недельных категорий с пятью и более сбоями.</p>}
      </section>
    </>}
  </div>;
}
