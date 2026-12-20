import { useEffect, useRef, useState } from "react";
import { adminApi as api } from "./api";
import { saveBlob } from "../downloads";
import type { Application, EventSummary, Team } from "../types";
import { EmptyState, formatDateTime, Icon, LoadingState, SectionHeading, StatusPill, statusLabels, registrationDeclineLabel, statusTone } from "../ui";

export function ApplicationsManager({
  events,
  initialEventId,
  embedded = false,
  allowTeams = true,
  onChanged,
}: {
  events: EventSummary[];
  initialEventId?: number;
  embedded?: boolean;
  allowTeams?: boolean;
  onChanged?: () => void;
}) {
  const limited = events.filter(
    (event) => event.participation_policy !== "open",
  );
  const [eventId, setEventId] = useState<number | undefined>(initialEventId);
  const [items, setItems] = useState<Application[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [teamName, setTeamName] = useState("");
  const [memberUserId, setMemberUserId] = useState("");
  const [targetTeamId, setTargetTeamId] = useState("");
  const [filter, setFilter] = useState<
    "all" | "approved" | "submitted" | "waitlisted"
  >("all");
  const [teamFilter, setTeamFilter] = useState("all");
  const [defaultRejectionMessage, setDefaultRejectionMessage] = useState("");
  const [rejectingId, setRejectingId] = useState<number>();
  const [rejectionDraft, setRejectionDraft] = useState("");
  const [message, setMessage] = useState<string>();
  const [loading, setLoading] = useState(false);
  const requestIdRef = useRef(0);
  const load = async (id: number) => {
    const requestId = ++requestIdRef.current;
    setLoading(true);
    try {
      const [applications, eventTeams, eventDetails] = await Promise.all([
        api.eventApplications(id),
        api.eventTeams(id),
        api.adminEvent(id),
      ]);
      if (requestIdRef.current !== requestId) return;
      setItems(applications);
      setTeams(eventTeams);
      setDefaultRejectionMessage(eventDetails.rejection_message);
    } catch (reason) {
      if (requestIdRef.current !== requestId) return;
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить заявки",
      );
    } finally {
      if (requestIdRef.current === requestId) {
        setLoading(false);
      }
    }
  };
  useEffect(() => {
    if (
      initialEventId &&
      limited.some((event) => event.id === initialEventId)
    ) {
      setEventId(initialEventId);
    }
  }, [initialEventId, events]);
  useEffect(() => {
    if (!eventId) {
      requestIdRef.current += 1;
      setItems([]);
      setTeams([]);
      setLoading(false);
      return;
    }
    void load(eventId);
    return () => {
      requestIdRef.current += 1;
    };
  }, [eventId]);
  const review = async (
    id: number,
    status: "approved" | "waitlisted" | "rejected",
    decisionMessage?: string,
  ) => {
    try {
      await api.reviewApplication(id, status, decisionMessage);
      setMessage(
        status === "approved"
          ? "Участие подтверждено"
          : status === "waitlisted"
            ? "Заявка перемещена в лист ожидания"
            : "Заявка отклонена",
      );
      if (eventId) await load(eventId);
      onChanged?.();
      setRejectingId(undefined);
      setRejectionDraft("");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось изменить статус",
      );
    }
  };
  const createTeam = async (application: Application) => {
    if (!eventId) return;
    try {
      await api.organizerCreateTeam(
        eventId,
        teamName || `Команда ${application.user_id}`,
        application.user_id,
      );
      setTeamName("");
      setMessage("Команда создана, пользователь назначен капитаном");
      await load(eventId);
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать команду",
      );
    }
  };
  const addMember = async () => {
    if (!eventId || !targetTeamId || !memberUserId) return;
    try {
      await api.addTeamMember(Number(targetTeamId), Number(memberUserId));
      setMemberUserId("");
      setMessage("Участник добавлен в команду");
      await load(eventId);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось добавить участника",
      );
    }
  };
  const downloadApplications = async (format: "csv" | "xlsx") => {
    if (!eventId) return;
    try {
      const blob =
        format === "xlsx"
          ? await api.eventApplicationsXlsx(eventId)
          : await api.eventApplicationsCsv(eventId);
      const selected = limited.find((event) => event.id === eventId);
      const result = await saveBlob(
        blob,
        `itam-${selected?.slug || eventId}-applications.${format}`,
      );
      setMessage(
        result === "shared"
          ? "Файл передан в выбранное приложение"
          : `Скачивание ${format === "xlsx" ? "Excel" : "CSV"} началось`,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось выгрузить заявки",
      );
    }
  };
  const teamsById = new Map(teams.map((team) => [team.id, team.name]));
  const applicationTeamName = (item: Application): string | null => {
    if (item.team_id)
      return teamsById.get(item.team_id) || `Команда ${item.team_id}`;
    const teamField = item.form_snapshot.find(
      (field) => field.type === "team_select",
    );
    const value = teamField ? item.form_answers[teamField.id]?.trim() : "";
    return value && value !== "__no_team__" && value !== "__custom_team__"
      ? value
      : null;
  };
  const teamNames = Array.from(
    new Set(
      items
        .map(applicationTeamName)
        .filter((value): value is string => Boolean(value)),
    ),
  ).sort((left, right) => left.localeCompare(right, "ru"));
  const withoutTeamCount = items.filter(
    (item) => !applicationTeamName(item),
  ).length;
  const visibleItems = items.filter((item) => {
    if (filter !== "all" && item.status !== filter) return false;
    const teamName = applicationTeamName(item);
    if (teamFilter === "without_team") return teamName === null;
    if (teamFilter.startsWith("team:")) return teamName === teamFilter.slice(5);
    return true;
  });
  return (
    <>
      <SectionHeading
        title="Заявки"
        caption="Ответы, точное время подачи и решение по каждой заявке"
      />
      {!embedded && <>
      <label className="admin-select-card">
        <span>Мероприятие</span>
        <select
          value={eventId || ""}
          onChange={(event) => {
            setEventId(Number(event.target.value) || undefined);
            setTeamFilter("all");
            setRejectingId(undefined);
            setMessage(undefined);
          }}
        >
          <option value="">Выберите мероприятие с регистрацией</option>
          {limited.map((item) => (
            <option value={item.id} key={item.id}>
              {item.title}
            </option>
          ))}
        </select>
      </label>
      </>}
      {!limited.length && (
        <EmptyState
          icon="lock"
          title="Нет мероприятий с регистрацией"
          text="Заявки появятся после публикации события с регистрацией."
        />
      )}
      {eventId && (
        <>
          {!embedded && <>
          <div className="row-actions">
            <button
              className="secondary"
              type="button"
              onClick={() => void downloadApplications("csv")}
            >
              <Icon name="external" />
              Выгрузить CSV
            </button>
            <button
              className="secondary"
              type="button"
              onClick={() => void downloadApplications("xlsx")}
            >
              <Icon name="external" />
              Выгрузить Excel
            </button>
          </div>
          </>}
          <div
            className="chips admin-filter-chips"
            role="group"
            aria-label="Статус заявок"
          >
            {(
              [
                ["all", "Все"],
                ["submitted", "Новые"],
                ["waitlisted", "Ожидают"],
                ["approved", "Приняты"],
              ] as const
            ).map(([id, label]) => (
              <button
                aria-pressed={filter === id}
                className={filter === id ? "chip chip--active" : "chip"}
                key={id}
                type="button"
                onClick={() => setFilter(id)}
              >
                {label}
                <span>
                  {id === "all"
                    ? items.length
                    : items.filter((item) => item.status === id).length}
                </span>
              </button>
            ))}
          </div>
          {allowTeams && <>
          <label className="admin-select-card">
            <span>Команда</span>
            <select
              value={teamFilter}
              onChange={(event) => setTeamFilter(event.target.value)}
            >
              <option value="all">Все команды · {items.length}</option>
              <option value="without_team">
                Без команды · {withoutTeamCount}
              </option>
              {teamNames.map((name) => (
                <option value={`team:${name}`} key={name}>
                  {name} ·{" "}
                  {
                    items.filter((item) => applicationTeamName(item) === name)
                      .length
                  }
                </option>
              ))}
            </select>
          </label>
          </>}
          {message && (
            <p className="form-message" role="status">
              {message}
            </p>
          )}
          {loading ? (
            <LoadingState label="Загружаем заявки…" />
          ) : (
            <div className="admin-list">
              {visibleItems.map((item) => {
                const teamName = applicationTeamName(item);
                const answerRows = item.form_snapshot
                  .map((field) => ({
                    label: field.label,
                    value: item.form_answers[field.id],
                  }))
                  .filter((answer) => answer.value);
                return (
                  <article className="admin-row application-row" key={item.id}>
                    <div className="application-row__identity">
                      <StatusPill tone={statusTone(item.status)}>
                        {item.declined_by_participant
                          ? registrationDeclineLabel(events.find((event) => event.id === eventId)?.approval_required)
                          : item.status === "rejected" ? "Отклонена администратором" : statusLabels[item.status] || item.status}
                      </StatusPill>
                      {item.awaiting_confirmation_response && <StatusPill tone="warning">Ожидает ответа</StatusPill>}
                      <strong>
                        {item.form_answers.full_name || item.user_display_name ||
                          `Пользователь ${item.user_id}`}
                      </strong>
                      <small>
                        <Icon
                          name={
                            item.application_type === "team" ? "users" : "user"
                          }
                          size={14}
                        />
                        {item.user_username
                          ? `@${item.user_username}`
                          : `Telegram ID ${item.user_id}`}
                        {item.user_educational_group
                          ? ` · ${item.user_educational_group}`
                          : ""}
                      </small>
                      <small>
                        <Icon name="clock" size={14} />
                        Подана {formatDateTime(item.created_at)}
                      </small>
                      {allowTeams && <>
                      <small>
                        <Icon name="users" size={14} />
                        {teamName ? `Команда: ${teamName}` : "Без команды"}
                      </small>
                      </>}
                      {item.note && <span>{item.note}</span>}
                    </div>
                    {["submitted", "waitlisted"].includes(item.status) && (
                      <div className="row-actions">
                        {allowTeams && item.application_type === "individual" && (
                          <button
                            onClick={() => void createTeam(item)}
                            type="button"
                          >
                            <Icon name="users" size={16} />
                            Сделать капитаном
                          </button>
                        )}
                        <button
                          className="button-accent-subtle"
                          onClick={() => void review(item.id, "approved")}
                          type="button"
                        >
                          <Icon name="check" size={16} />
                          Принять
                        </button>
                        {item.status !== "waitlisted" && (
                          <button
                            onClick={() => void review(item.id, "waitlisted")}
                            type="button"
                          >
                            В ожидание
                          </button>
                        )}
                        <button
                          className="button-danger-subtle"
                          onClick={() => {
                            setRejectingId(item.id);
                            setRejectionDraft(
                              defaultRejectionMessage ||
                                `Привет! Твоя заявка на мероприятие не прошла отбор. Спасибо за интерес. Следи за афишей — впереди будут новые возможности.`,
                            );
                          }}
                          type="button"
                        >
                          Отклонить
                        </button>
                      </div>
                    )}
                    {rejectingId === item.id && (
                      <div className="application-rejection-editor">
                        <label>
                          Сообщение участнику
                          <textarea
                            autoFocus
                            maxLength={4000}
                            value={rejectionDraft}
                            onChange={(event) =>
                              setRejectionDraft(event.target.value)
                            }
                          />
                          <small>
                            Можно изменить текст только для этой заявки.
                          </small>
                        </label>
                        <div className="row-actions">
                          <button
                            className="danger-button"
                            disabled={!rejectionDraft.trim()}
                            onClick={() =>
                              void review(
                                item.id,
                                "rejected",
                                rejectionDraft.trim(),
                              )
                            }
                            type="button"
                          >
                            Отказать и отправить
                          </button>
                          <button
                            onClick={() => {
                              setRejectingId(undefined);
                              setRejectionDraft("");
                            }}
                            type="button"
                          >
                            Отмена
                          </button>
                        </div>
                      </div>
                    )}
                    {answerRows.length > 0 && (
                      <details className="application-answers" open>
                        <summary>
                          <Icon name="book" size={16} />
                          Ответы · {answerRows.length}
                        </summary>
                        <dl>
                          {answerRows.flatMap((answer, index) => [
                            <dt key={`${index}-label`}>{answer.label}</dt>,
                            <dd key={`${index}-value`}>
                              {answer.value === "__no_team__"
                                ? "Команды пока нет"
                                : answer.value}
                            </dd>,
                          ])}
                        </dl>
                      </details>
                    )}
                  </article>
                );
              })}
            </div>
          )}
          {!loading && !visibleItems.length && (
            <EmptyState
              icon="users"
              title="В этой категории пусто"
              text="Новые заявки появятся здесь автоматически."
            />
          )}
          {teams.length > 0 && (
            <>
              <SectionHeading
                title="Команды"
                caption={`${teams.length} создано`}
              />
              <div className="inline-team-form">
                <label>
                  <span className="visually-hidden">Команда</span>
                  <select
                    value={targetTeamId}
                    onChange={(event) => setTargetTeamId(event.target.value)}
                  >
                    <option value="">Выберите команду</option>
                    {teams.map((team) => (
                      <option value={team.id} key={team.id}>
                        {team.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="visually-hidden">Telegram ID участника</span>
                  <input
                    type="number"
                    value={memberUserId}
                    onChange={(event) => setMemberUserId(event.target.value)}
                    placeholder="Telegram ID участника"
                  />
                </label>
                <button type="button" onClick={() => void addMember()}>
                  <Icon name="plus" size={16} />
                  Добавить
                </button>
              </div>
              <div className="admin-list">
                {teams.map((team) => (
                  <article className="admin-row" key={team.id}>
                    <div>
                      <StatusPill tone={statusTone(team.status)}>
                        {statusLabels[team.status] || team.status}
                      </StatusPill>
                      <strong>{team.name}</strong>
                      {(team.awaiting_confirmation_count ?? 0) > 0 && (
                        <StatusPill tone="warning">Ожидают ответа: {team.awaiting_confirmation_count}</StatusPill>
                      )}
                      <small>
                        <Icon name="users" size={14} />
                        {team.member_user_ids.length} участников · капитан{" "}
                        {team.captain_user_id}
                      </small>
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}
