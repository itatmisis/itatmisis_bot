import { useEffect, useState } from "react";
import { adminApi as api } from "./api";
import type { OnboardingAdminDashboard, OnboardingParticipant } from "../types";
import { confirmAction } from "../telegram";
import { EmptyState, Icon, LoadingState, SectionHeading, StatusPill } from "../ui";
import { countRu, pluralizeRu } from "./shared";

function participantMatchesOnboardingFilter(
  participant: OnboardingParticipant,
  filter: "all" | "in_progress" | "awaiting_reward" | "issued",
): boolean {
  if (filter === "in_progress") return !participant.completed_at;
  if (filter === "awaiting_reward")
    return Boolean(participant.completed_at && !participant.reward_issued_at);
  if (filter === "issued") return Boolean(participant.reward_issued_at);
  return true;
}

function OnboardingAnalytics({
  dashboard,
}: {
  dashboard: OnboardingAdminDashboard;
}) {
  const total = dashboard.participants.length;
  const taskDefinitions = [
    {
      id: "profile",
      label: "Заполнили профиль",
      enabled: dashboard.require_profile_completed,
      completed: (participant: OnboardingParticipant) =>
        participant.profile_completed,
    },
    {
      id: "club_subscription",
      label: "Подписались на клуб",
      enabled: dashboard.required_club_subscriptions > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.club_subscriptions >= dashboard.required_club_subscriptions,
    },
    {
      id: "article_views",
      label: "Открыли карточки витрины",
      enabled: dashboard.required_article_views > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.article_views >= dashboard.required_article_views,
    },
    {
      id: "event_plans",
      label: "Добавили событие в планы",
      enabled: dashboard.required_event_plans > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.event_plans >= dashboard.required_event_plans,
    },
    {
      id: "stand_checkins",
      label: "Зачекинились у клубов",
      enabled: dashboard.required_stand_checkins > 0,
      completed: (participant: OnboardingParticipant) =>
        participant.stand_checkins >= dashboard.required_stand_checkins,
    },
  ].filter((task) => task.enabled);
  const totalTasks = taskDefinitions.length;
  const taskMetrics = taskDefinitions.map((task) => ({
    ...task,
    count: dashboard.participants.filter(task.completed).length,
  }));
  const distribution = Array.from(
    { length: totalTasks + 1 },
    (_, completedTasks) => ({
      completedTasks,
      count: dashboard.participants.filter(
        (participant) => participant.completed_tasks === completedTasks,
      ).length,
    }),
  );
  const distributionMaximum = Math.max(
    1,
    ...distribution.map((item) => item.count),
  );
  const completionRate =
    total > 0 ? Math.round((dashboard.completed_count / total) * 100) : 0;

  return (
    <section
      className="onboarding-analytics"
      aria-labelledby="onboarding-analytics-title"
    >
      <div className="admin-heading">
        <div>
          <h2 id="onboarding-analytics-title">Аналитика маршрута</h2>
          <p>Прогресс участников на текущий момент</p>
        </div>
      </div>
      <div className="onboarding-admin-stats">
        <div>
          <strong>{dashboard.enrolled_count}</strong>
          <span>начали</span>
        </div>
        <div>
          <strong>{dashboard.completed_count}</strong>
          <span>завершили</span>
        </div>
        <div>
          <strong>{completionRate}%</strong>
          <span>завершили маршрут</span>
        </div>
        <div>
          <strong>{dashboard.awaiting_reward_count}</strong>
          <span>ждут стикеры</span>
        </div>
        <div>
          <strong>{dashboard.reward_issued_count}</strong>
          <span>получили стикеры</span>
        </div>
      </div>
      <div className="onboarding-analytics-grid">
        <section
          className="onboarding-chart"
          aria-labelledby="onboarding-task-chart-title"
        >
          <div className="onboarding-chart__heading">
            <strong id="onboarding-task-chart-title">Выполнение заданий</strong>
            <span>Участники, которые закрыли каждый шаг</span>
          </div>
          <div className="onboarding-bar-list">
            {taskMetrics.map((task) => {
              const percentage =
                total > 0 ? Math.round((task.count / total) * 100) : 0;
              return (
                <div className="onboarding-bar" key={task.id}>
                  <div>
                    <span>{task.label}</span>
                    <strong>
                      {task.count} · {percentage}%
                    </strong>
                  </div>
                  <div
                    className="progress-track"
                    role="img"
                    aria-label={`${task.label}: ${task.count} из ${total}`}
                  >
                    <span style={{ width: `${percentage}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </section>
        <section
          className="onboarding-chart"
          aria-labelledby="onboarding-progress-chart-title"
        >
          <div className="onboarding-chart__heading">
            <strong id="onboarding-progress-chart-title">
              Распределение по прогрессу
            </strong>
            <span>Сколько заданий выполнено</span>
          </div>
          <div className="onboarding-distribution">
            {distribution.map((item) => (
              <div
                className="onboarding-distribution__row"
                key={item.completedTasks}
              >
                <span>
                  {item.completedTasks} из {totalTasks}
                </span>
                <div
                  className="onboarding-distribution__track"
                  role="img"
                  aria-label={`${item.completedTasks} из ${totalTasks}: ${countRu(item.count, "участник", "участника", "участников")}`}
                >
                  <span
                    style={{
                      width: `${(item.count / distributionMaximum) * 100}%`,
                    }}
                  />
                </div>
                <strong>{item.count}</strong>
              </div>
            ))}
          </div>
        </section>
      </div>
    </section>
  );
}

export function OnboardingManager({
  onEventsChanged,
}: {
  onEventsChanged: () => void;
}) {
  const [dashboard, setDashboard] = useState<OnboardingAdminDashboard | null>();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<
    "all" | "in_progress" | "awaiting_reward" | "issued"
  >("all");
  const [startsAt, setStartsAt] = useState("2026-09-01T09:00");
  const [endsAt, setEndsAt] = useState("2026-09-01T18:00");
  const [placeName, setPlaceName] = useState("");
  const [placeDetails, setPlaceDetails] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();

  const load = () => {
    setMessage(undefined);
    void api
      .adminOnboarding()
      .then(setDashboard)
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить маршрут",
        ),
      );
  };
  useEffect(load, []);

  if (dashboard === undefined)
    return message ? (
      <div className="admin-load-error">
        <EmptyState
          icon="sparkles"
          title="Маршрут не загрузился"
          text="Обновите авторизацию и попробуйте снова."
        />
        <button
          className="secondary secondary--fit"
          type="button"
          onClick={load}
        >
          Повторить
        </button>
      </div>
    ) : (
      <LoadingState label="Загружаем маршрут первого дня…" />
    );
  if (dashboard === null)
    return (
      <EmptyState
        icon="sparkles"
        title="Маршрут ещё не создан"
        text="Добавьте активный маршрут в базе данных перед началом регистрации."
      />
    );

  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  const participants = dashboard.participants.filter((participant) => {
    const matchesQuery =
      !normalizedQuery ||
      `${participant.display_name} ${participant.username || ""} ${participant.educational_group || ""}`
        .toLocaleLowerCase("ru-RU")
        .includes(normalizedQuery);
    return (
      matchesQuery && participantMatchesOnboardingFilter(participant, filter)
    );
  });

  const prepareStands = async () => {
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.prepareOnboardingStands(dashboard.challenge_id, {
        starts_at: new Date(startsAt).toISOString(),
        ends_at: new Date(endsAt).toISOString(),
        place_name: placeName.trim(),
        place_details: placeDetails.trim(),
      });
      setMessage(
        result.created_event_ids.length
          ? `Создано ${result.created_event_ids.length} черновиков. Проверьте их и опубликуйте программу.`
          : "Стойки уже подготовлены. Существующие настройки не изменены.",
      );
      onEventsChanged();
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось подготовить стойки",
      );
    } finally {
      setBusy(false);
    }
  };

  const publishProgram = async () => {
    if (
      !dashboard.campaign_id ||
      !(await confirmAction(
        "Опубликовать все черновики стоек? После этого они появятся в общей афише.",
      ))
    )
      return;
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.publishCampaignProgram(dashboard.campaign_id);
      setMessage(
        `Опубликовано ${result.published_event_ids.length} ${pluralizeRu(result.published_event_ids.length, "событие", "события", "событий")}.`,
      );
      onEventsChanged();
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось опубликовать стойки",
      );
    } finally {
      setBusy(false);
    }
  };

  const saveRequirements = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateOnboarding(dashboard.challenge_id, {
        title: String(form.get("title") || "").trim(),
        description: String(form.get("description") || "").trim(),
        reward_title: String(form.get("reward_title") || "").trim(),
        status: String(form.get("status") || "active"),
        required_club_subscriptions: Number(
          form.get("required_club_subscriptions"),
        ),
        required_article_views: Number(form.get("required_article_views")),
        required_event_plans: Number(form.get("required_event_plans")),
        required_stand_checkins: Number(form.get("required_stand_checkins")),
      });
      setDashboard(updated);
      setMessage("Условия маршрута сохранены.");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить условия",
      );
    } finally {
      setBusy(false);
    }
  };

  const changeReward = async (
    participant: OnboardingParticipant,
    issued: boolean,
  ) => {
    setBusy(true);
    setMessage(undefined);
    try {
      if (issued)
        await api.issueOnboardingReward(
          dashboard.challenge_id,
          participant.user_id,
        );
      else
        await api.revokeOnboardingReward(
          dashboard.challenge_id,
          participant.user_id,
        );
      setMessage(
        issued
          ? `Стикеры выданы: ${participant.display_name}.`
          : `Отметка о выдаче снята: ${participant.display_name}.`,
      );
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось изменить отметку",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <SectionHeading
        title="Первый день"
        caption="Маршрут знакомства и выдача стикеров"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <OnboardingAnalytics dashboard={dashboard} />

      <details
        className="admin-disclosure"
        open={dashboard.stands.length === 0}
      >
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="qr" />
          </span>
          <span>
            <strong>Стойки клубов</strong>
            <small>Отдельное событие и QR‑код для каждого клуба</small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <div className="admin-form admin-form--inside">
          <div className="audience-warning">
            <Icon name="lock" />
            <span>
              <strong>Сначала создаются черновики</strong>
              <small>
                Проверьте время и место. Публикация выполняется отдельной
                кнопкой для всей программы.
              </small>
            </span>
          </div>
          <div className="form-grid">
            <label>
              Начало работы стоек
              <input
                type="datetime-local"
                value={startsAt}
                onChange={(event) => setStartsAt(event.target.value)}
              />
            </label>
            <label>
              Окончание
              <input
                type="datetime-local"
                value={endsAt}
                onChange={(event) => setEndsAt(event.target.value)}
              />
            </label>
            <label>
              Место
              <input
                value={placeName}
                onChange={(event) => setPlaceName(event.target.value)}
              />
            </label>
            <label>
              Как найти
              <input
                value={placeDetails}
                onChange={(event) => setPlaceDetails(event.target.value)}
              />
            </label>
          </div>
          <div className="row-actions">
            <button
              className="secondary"
              disabled={
                busy || !startsAt || !endsAt || placeName.trim().length < 2
              }
              type="button"
              onClick={() => void prepareStands()}
            >
              <Icon name="plus" />
              Создать недостающие черновики
            </button>
            {dashboard.stands.length > 0 && (
              <button
                className="primary primary--fit"
                disabled={busy || !dashboard.campaign_id}
                type="button"
                onClick={() => void publishProgram()}
              >
                <Icon name="send" />
                Опубликовать всю программу
              </button>
            )}
          </div>
          <div className="admin-list">
            {dashboard.stands.map((stand) => (
              <div className="admin-row" key={stand.club_id}>
                <div>
                  <strong>{stand.club_title}</strong>
                  <small>
                    {stand.event_title} ·{" "}
                    {stand.event_status === "published"
                      ? "опубликовано"
                      : "черновик"}
                  </small>
                </div>
                <StatusPill
                  tone={
                    stand.event_status === "published" ? "success" : "neutral"
                  }
                >
                  {stand.event_status === "published" ? "Готово" : "Проверить"}
                </StatusPill>
              </div>
            ))}
          </div>
        </div>
      </details>

      <details className="admin-disclosure">
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="admin" />
          </span>
          <span>
            <strong>Условия маршрута</strong>
            <small>Задания и награда для участника</small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void saveRequirements(event)}
        >
          <label>
            Название
            <input name="title" defaultValue={dashboard.title} required />
          </label>
          <label>
            Описание
            <textarea name="description" defaultValue={dashboard.description} />
          </label>
          <label>
            Награда
            <input name="reward_title" defaultValue={dashboard.reward_title} />
          </label>
          <div className="form-grid">
            <label>
              Статус
              <select name="status" defaultValue={dashboard.status}>
                <option value="draft">Черновик</option>
                <option value="active">Активен</option>
                <option value="finished">Завершён</option>
                <option value="archived">Архив</option>
              </select>
            </label>
            <label>
              Подписок на клуб
              <input
                name="required_club_subscriptions"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_club_subscriptions}
              />
            </label>
            <label>
              Карточек витрины
              <input
                name="required_article_views"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_article_views}
              />
            </label>
            <label>
              Событий в планах
              <input
                name="required_event_plans"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_event_plans}
              />
            </label>
            <label>
              Разных стоек
              <input
                name="required_stand_checkins"
                type="number"
                min={0}
                max={20}
                defaultValue={dashboard.required_stand_checkins}
              />
            </label>
          </div>
          <button
            className="secondary secondary--fit"
            disabled={busy}
            type="submit"
          >
            <Icon name="check" />
            Сохранить
          </button>
        </form>
      </details>

      <div className="admin-heading">
        <div>
          <h2>Участники</h2>
          <p>
            {participants.length} из {dashboard.participants.length}
          </p>
        </div>
      </div>
      <label className="search-field">
        <Icon name="search" />
        <span className="visually-hidden">Поиск участника</span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Имя, username или группа"
        />
      </label>
      <div
        className="chips admin-filter-chips"
        role="group"
        aria-label="Статус маршрута"
      >
        {(
          [
            ["all", "Все"],
            ["in_progress", "Проходят"],
            ["awaiting_reward", "Ждут стикеры"],
            ["issued", "Выдано"],
          ] as const
        ).map(([value, label]) => (
          <button
            aria-pressed={filter === value}
            className={filter === value ? "chip chip--active" : "chip"}
            key={value}
            onClick={() => setFilter(value)}
            type="button"
          >
            {label}
          </button>
        ))}
      </div>
      <div className="admin-list onboarding-participant-list">
        {participants.map((participant) => (
          <div
            className="admin-row admin-row--stacked onboarding-participant"
            key={participant.user_id}
          >
            <div>
              <strong>{participant.display_name}</strong>
              <small>
                {participant.username
                  ? `@${participant.username}`
                  : `ID ${participant.user_id}`}
                {participant.educational_group
                  ? ` · ${participant.educational_group}`
                  : ""}
              </small>
              <small>
                Профиль {participant.profile_completed ? "✓" : "—"} · клубы{" "}
                {participant.club_subscriptions}/
                {dashboard.required_club_subscriptions} · карточки{" "}
                {participant.article_views}/{dashboard.required_article_views} ·
                планы {participant.event_plans}/{dashboard.required_event_plans}{" "}
                · стойки {participant.stand_checkins}/
                {dashboard.required_stand_checkins}
              </small>
            </div>
            <StatusPill
              tone={
                participant.reward_issued_at
                  ? "success"
                  : participant.completed_at
                    ? "accent"
                    : "neutral"
              }
            >
              {participant.reward_issued_at
                ? "Стикеры выданы"
                : participant.completed_at
                  ? "Маршрут пройден"
                  : `${participant.completed_tasks} из ${participant.total_tasks}`}
            </StatusPill>
            <div className="row-actions">
              {participant.username && (
                <a
                  className="secondary"
                  href={`https://t.me/${participant.username}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <Icon name="send" />
                  Открыть Telegram
                </a>
              )}
              {participant.completed_at &&
                (participant.reward_issued_at ? (
                  <button
                    disabled={busy}
                    type="button"
                    onClick={() => void changeReward(participant, false)}
                  >
                    Отменить отметку
                  </button>
                ) : (
                  <button
                    className="primary"
                    disabled={busy}
                    type="button"
                    onClick={() => void changeReward(participant, true)}
                  >
                    <Icon name="check" />
                    Выдать стикеры
                  </button>
                ))}
            </div>
          </div>
        ))}
      </div>
      {!participants.length && (
        <EmptyState
          icon="users"
          title="Участники не найдены"
          text="Измените поиск или фильтр."
        />
      )}
    </>
  );
}
