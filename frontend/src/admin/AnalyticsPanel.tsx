import { useEffect, useState } from "react";
import { adminApi as api } from "./api";
import { saveBlob } from "../downloads";
import type { AnalyticsSummary, AttributionCatalog, Campaign } from "../types";
import { EmptyState, formatDateTime, Icon, type IconName, LoadingState, SectionHeading } from "../ui";
import { analyticsOriginLabels, countRu, formatAnalyticsDay, pluralizeRu } from "./shared";

export function AnalyticsPanel({ campaigns }: { campaigns: Campaign[] }) {
  const [campaignId, setCampaignId] = useState<number>();
  const [data, setData] = useState<AnalyticsSummary>();
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [originFilter, setOriginFilter] = useState("");
  const [activityTypeFilter, setActivityTypeFilter] = useState("");
  const [clubFilter, setClubFilter] = useState("");
  const [clubRoleFilter, setClubRoleFilter] = useState<
    "any" | "lead" | "participant"
  >("any");
  const [partnerFilter, setPartnerFilter] = useState("");
  const [error, setError] = useState<string>();
  const [retryKey, setRetryKey] = useState(0);
  const [csvBusy, setCsvBusy] = useState(false);
  const [csvError, setCsvError] = useState<string>();
  useEffect(() => {
    let active = true;
    setError(undefined);
    void api
      .analytics(campaignId)
      .then((result) => {
        if (active) setData(result);
      })
      .catch((reason) => {
        if (active) {
          setError(
            reason instanceof Error
              ? reason.message
              : "Не удалось загрузить аналитику",
          );
        }
      });
    return () => {
      active = false;
    };
  }, [campaignId, retryKey]);
  useEffect(() => {
    let active = true;
    void api
      .attributionCatalog()
      .then((result) => {
        if (active) setCatalog(result);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  if (error && !data) {
    return (
      <EmptyState
        icon="chart"
        title="Не удалось загрузить аналитику"
        text={error}
        action={
          <button
            className="secondary secondary--fit"
            type="button"
            onClick={() => setRetryKey((value) => value + 1)}
          >
            Повторить
          </button>
        }
      />
    );
  }
  if (!data) return <LoadingState label="Собираем аналитику…" />;
  const metrics: Array<[string, number, IconName, string]> = [
    [
      "Уникальные открытия",
      data.unique_opens,
      "users",
      "Пользователи, открывшие Mini App",
    ],
    [
      "Просмотры событий",
      data.event_views,
      "calendar",
      "Уникальные пользователи с просмотром карточки",
    ],
    ["Добавили в планы", data.planned, "bell", "Уникальные пользователи"],
    ["Подали заявки", data.applications, "book", "Без отозванных заявок"],
    ["Посетили", data.attended, "check", "Уникальные подтверждённые участники"],
    [
      "Посетили 2+",
      data.participants_2_plus,
      "trophy",
      "Два и более подтверждённых посещения",
    ],
    [
      "Пришли спонтанно",
      data.spontaneous_attendance,
      "sparkles",
      "Без плана и одобренной заявки",
    ],
    [
      "Ошибки чекина",
      data.checkin_failures,
      "qr",
      `${data.checkin_attempts} ${pluralizeRu(data.checkin_attempts, "попытка", "попытки", "попыток")} всего`,
    ],
  ];
  const downloadCsv = async () => {
    if (csvBusy) return;
    setCsvBusy(true);
    setCsvError(undefined);
    try {
      const blob = await api.analyticsCsv(campaignId, {
        activity_origin: originFilter || undefined,
        activity_type_id: activityTypeFilter || undefined,
        club_id: clubFilter || undefined,
        club_role: clubFilter ? clubRoleFilter : undefined,
        partner_id: partnerFilter || undefined,
      });
      await saveBlob(blob, `itam-analytics-${campaignId || "all"}.csv`);
    } catch (reason) {
      setCsvError(
        reason instanceof Error ? reason.message : "Не удалось выгрузить CSV",
      );
    } finally {
      setCsvBusy(false);
    }
  };
  const percent = (value: number | null) =>
    value === null ? "—" : `${value}%`;
  const visibleEventMetrics = data.events.filter((item) => {
    if (originFilter && item.activity_origin !== originFilter) return false;
    if (
      activityTypeFilter &&
      item.activity_type_id !== Number(activityTypeFilter)
    )
      return false;
    if (partnerFilter && !item.partner_ids.includes(Number(partnerFilter)))
      return false;
    if (!clubFilter) return true;
    const clubId = Number(clubFilter);
    if (clubRoleFilter === "lead") return item.lead_club_id === clubId;
    if (clubRoleFilter === "participant")
      return item.participating_club_ids.includes(clubId);
    return (
      item.lead_club_id === clubId ||
      item.participating_club_ids.includes(clubId)
    );
  });
  return (
    <>
      <div className="admin-heading">
        <div>
          <h2>Аналитика</h2>
          <p>
            От информирования до посещения и следующего шага · московское время
          </p>
          {data.freshness_at && (
            <small>Данные обновлены {formatDateTime(data.freshness_at)}</small>
          )}
        </div>
        <div className="analytics-actions">
          <label>
            <span className="visually-hidden">Кампания</span>
            <select
              value={campaignId || ""}
              onChange={(event) => {
                setData(undefined);
                setCampaignId(Number(event.target.value) || undefined);
              }}
            >
              <option value="">Все события</option>
              {campaigns.map((item) => (
                <option value={item.id} key={item.id}>
                  {item.title}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            disabled={csvBusy}
            type="button"
            onClick={() => void downloadCsv()}
          >
            <Icon name="external" />
            {csvBusy ? "Выгружаем…" : "CSV"}
          </button>
        </div>
      </div>
      {error && (
        <p className="form-message error-text" role="alert">
          {error}
        </p>
      )}
      {csvError && (
        <p className="form-message error-text" role="alert">
          {csvError}
        </p>
      )}
      <details className="metric-definitions">
        <summary>Как считаются показатели</summary>
        <p>
          Пользователи учитываются один раз в каждом показателе. Посещение
          считается после подтверждённой отметки; отменённые отметки
          исключаются. «Спонтанно» означает без плана и одобренной заявки. Один
          просмотр ещё не считается следующим шагом.
        </p>
      </details>
      <div className="metric-grid">
        {metrics.map(([label, value, icon, hint]) => (
          <div className="metric" key={label}>
            <span className="metric__icon">
              <Icon name={icon} />
            </span>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>{hint}</small>
          </div>
        ))}
      </div>
      <div className="conversion-grid">
        <div>
          <span>Просмотр → план</span>
          <strong>{percent(data.view_to_plan_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.view_to_plan_percent || 0)}%`,
              }}
            />
          </div>
        </div>
        <div>
          <span>План → посещение</span>
          <strong>{percent(data.plan_to_attendance_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.plan_to_attendance_percent || 0)}%`,
              }}
            />
          </div>
        </div>
        <div>
          <span>Подтверждение → посещение</span>
          <strong>{percent(data.confirmed_to_attendance_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.confirmed_to_attendance_percent || 0)}%`,
              }}
            />
          </div>
        </div>
        <div>
          <span>Фестиваль → шаг за 14 дней</span>
          <strong>{percent(data.festival_to_semester_14d_percent)}</strong>
          <div className="progress-track">
            <span
              style={{
                width: `${Math.min(100, data.festival_to_semester_14d_percent || 0)}%`,
              }}
            />
          </div>
        </div>
      </div>
      <SectionHeading
        title="Каналы"
        caption="Источник, канал и кампания → открытие → следующий шаг"
      />
      <div className="source-metrics">
        {data.sources.map((item) => (
          <div
            key={[
              item.source,
              item.medium,
              item.attribution_campaign,
              item.content,
            ].join("|")}
          >
            <strong>
              {item.source === "organic"
                ? "Прямые и органические переходы"
                : item.source}
              {item.medium ? ` / ${item.medium}` : ""}
            </strong>
            <small>
              {[item.attribution_campaign, item.content]
                .filter(Boolean)
                .join(" · ") || "без кампании"}
            </small>
            <span>
              {countRu(item.opens, "открытие", "открытия", "открытий")}
            </span>
            <span>
              {countRu(item.event_views, "просмотр", "просмотра", "просмотров")}{" "}
              · {countRu(item.plans, "план", "плана", "планов")}
            </span>
            <span>
              {countRu(item.applications, "заявка", "заявки", "заявок")} ·{" "}
              {countRu(item.attendance, "посещение", "посещения", "посещений")}{" "}
              ·{" "}
              {countRu(
                item.next_steps,
                "следующий шаг",
                "следующих шага",
                "следующих шагов",
              )}
            </span>
          </div>
        ))}
      </div>
      <SectionHeading
        title="Происхождение контента"
        caption="Собственные, партнёрские и внешние активности"
      />
      <div className="source-metrics">
        {data.origins.map((item) => (
          <div key={item.activity_origin}>
            <strong>
              {analyticsOriginLabels[item.activity_origin] ||
                item.activity_origin}
            </strong>
            <span>
              {countRu(
                item.activities,
                "активность",
                "активности",
                "активностей",
              )}
            </span>
            <span>
              {countRu(item.views, "просмотр", "просмотра", "просмотров")} ·{" "}
              {countRu(item.planned, "план", "плана", "планов")}
            </span>
            <span>
              {countRu(item.attended, "посещение", "посещения", "посещений")}
            </span>
          </div>
        ))}
      </div>
      <SectionHeading title="Динамика по дням" caption="Московское время" />
      <div className="source-metrics">
        {data.days.map((item) => (
          <div key={item.day}>
            <strong>{formatAnalyticsDay(item.day)}</strong>
            <span>
              {countRu(item.views, "просмотр", "просмотра", "просмотров")} ·{" "}
              {countRu(item.plans, "план", "плана", "планов")}
            </span>
            <span>
              {countRu(item.applications, "заявка", "заявки", "заявок")} ·{" "}
              {countRu(item.attendance, "посещение", "посещения", "посещений")}
            </span>
          </div>
        ))}
      </div>
      <SectionHeading
        title="По мероприятиям"
        caption={`${visibleEventMetrics.length} из ${data.events.length} · фильтры применяются и к CSV`}
      />
      <div className="form-grid admin-list-filters">
        <label>
          Происхождение
          <select
            value={originFilter}
            onChange={(event) => setOriginFilter(event.target.value)}
          >
            <option value="">Все</option>
            <option value="own">Собственные</option>
            <option value="partner">Партнёрские</option>
            <option value="external">Внешние</option>
            <option value="unknown">Не указано</option>
          </select>
        </label>
        <label>
          Тип
          <select
            value={activityTypeFilter}
            onChange={(event) => setActivityTypeFilter(event.target.value)}
          >
            <option value="">Все</option>
            {catalog?.activity_types.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Клуб / программа
          <select
            value={clubFilter}
            onChange={(event) => setClubFilter(event.target.value)}
          >
            <option value="">Все</option>
            {catalog?.units.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Роль клуба
          <select
            disabled={!clubFilter}
            value={clubRoleFilter}
            onChange={(event) =>
              setClubRoleFilter(
                event.target.value as "any" | "lead" | "participant",
              )
            }
          >
            <option value="any">Любая</option>
            <option value="lead">Ведущий</option>
            <option value="participant">Соорганизатор</option>
          </select>
        </label>
        <label>
          Партнёр
          <select
            value={partnerFilter}
            onChange={(event) => setPartnerFilter(event.target.value)}
          >
            <option value="">Все</option>
            {catalog?.partners.map((item) => (
              <option value={item.id} key={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
      </div>
      {visibleEventMetrics.length ? (
        <div
          className="admin-table"
          role="table"
          aria-label="Статистика мероприятий"
        >
          <div className="table-row table-head" role="row">
            <span>Событие</span>
            <span>Просмотры</span>
            <span>Планы</span>
            <span>Пришли</span>
            <span>Не дошли</span>
          </div>
          {visibleEventMetrics.map((item) => (
            <div className="table-row" role="row" key={item.event_id}>
              <strong>
                {item.title}
                <small>
                  {item.lead_club || "Без владельца"} ·{" "}
                  {item.activity_type || "Тип не задан"} ·{" "}
                  {analyticsOriginLabels[item.activity_origin] ||
                    item.activity_origin}
                </small>
              </strong>
              <span>{item.views}</span>
              <span>{item.planned}</span>
              <span className="positive">{item.attended}</span>
              <span className={item.no_show > 0 ? "negative" : ""}>
                {item.no_show}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState
          icon="chart"
          title="Пока нет данных"
          text="Метрики появятся после публикации событий и первых действий пользователей."
        />
      )}
    </>
  );
}
