import { useEffect, useMemo, useRef, useState } from "react";
import { adminApi as api } from "./api";
import { saveBlob } from "../downloads";
import type { AdminUserSummary, AttributionCatalog, Campaign, EventSummary, RoleReviewStatus, Series } from "../types";
import { EmptyState, formatDateTime, Icon, LoadingState, SectionHeading } from "../ui";

export function RolesManager({
  events,
  campaigns,
  series,
  currentUserId,
}: {
  events: EventSummary[];
  campaigns: Campaign[];
  series: Series[];
  currentUserId?: number;
}) {
  const [query, setQuery] = useState("");
  const [admins, setAdmins] = useState<AdminUserSummary[]>([]);
  const [searchResults, setSearchResults] = useState<AdminUserSummary[]>([]);
  const [selectedUser, setSelectedUser] = useState<AdminUserSummary>();
  const [searching, setSearching] = useState(false);
  const [role, setRole] = useState("event_organizer");
  const [scopeType, setScopeType] = useState("event");
  const [scopeId, setScopeId] = useState("");
  const [message, setMessage] = useState<string>();
  const [grantFeedback, setGrantFeedback] = useState<{
    text: string;
    kind: "success" | "error";
  }>();
  const [granting, setGranting] = useState(false);
  const grantRequest = useRef(0);
  const [revokeTarget, setRevokeTarget] = useState<string>();
  const [review, setReview] = useState<RoleReviewStatus>();
  const [reviewNote, setReviewNote] = useState("");
  const [reviewOpen, setReviewOpen] = useState(false);
  const [catalog, setCatalog] = useState<AttributionCatalog>();

  useEffect(() => {
    grantRequest.current += 1;
    setGrantFeedback(undefined);
    setGranting(false);
  }, [selectedUser?.id, role, scopeType, scopeId]);

  const loadAdmins = async () => {
    try {
      const items = await api.roleUsers("");
      setAdmins(items);
      setSelectedUser((current) =>
        current
          ? items.find((item) => item.id === current.id) || current
          : current,
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить команду",
      );
    }
  };

  useEffect(() => {
    void Promise.all([
      loadAdmins(),
      api
        .roleReviewStatus()
        .then(setReview)
        .catch(() => undefined),
      api
        .attributionCatalog()
        .then(setCatalog)
        .catch(() => undefined),
    ]);
  }, []);

  useEffect(() => {
    const normalized = query.trim();
    if (!normalized) {
      setSearchResults([]);
      setSearching(false);
      return;
    }
    let cancelled = false;
    setSearching(true);
    const timer = window.setTimeout(() => {
      void api
        .roleUsers(normalized)
        .then((items) => {
          if (!cancelled) setSearchResults(items);
        })
        .catch((reason) => {
          if (!cancelled)
            setMessage(reason instanceof Error ? reason.message : "Ошибка");
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query]);

  const scopeOptions = useMemo(() => {
    if (scopeType === "event")
      return events.map((item) => ({ id: item.id, title: item.title }));
    if (scopeType === "series")
      return series.map((item) => ({ id: item.id, title: item.title }));
    if (scopeType === "campaign")
      return campaigns.map((item) => ({ id: item.id, title: item.title }));
    if (scopeType === "club")
      return (catalog?.units || []).map((item) => ({
        id: item.id,
        title: item.title,
      }));
    if (scopeType === "community") return [{ id: 1, title: "Сообщество ITAM" }];
    return [];
  }, [campaigns, catalog, events, scopeType, series]);

  useEffect(() => {
    if (scopeType === "platform") {
      setScopeId("");
      return;
    }
    if (!scopeOptions.some((item) => String(item.id) === scopeId)) {
      setScopeId(scopeOptions[0] ? String(scopeOptions[0].id) : "");
    }
  }, [scopeOptions, scopeType, scopeId]);

  const chooseRole = (nextRole: string) => {
    setRole(nextRole);
    if (
      nextRole === "external_consultant" ||
      nextRole === "coworking_manager" ||
      nextRole === "mentorship_manager" ||
      nextRole === "media_editor"
    ) {
      setScopeType("community");
      setScopeId("1");
    } else if (nextRole === "course_teacher") {
      setScopeType("series");
    } else if (nextRole === "course_admin") {
      setScopeType("community");
      setScopeId("1");
    } else if (nextRole === "owner" || nextRole === "platform_admin") {
      setScopeType("platform");
      setScopeId("");
    }
  };
  const grant = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedUser || granting) return;
    const requestId = ++grantRequest.current;
    setGranting(true);
    setGrantFeedback(undefined);
    try {
      await api.grantRole({
        user_id: selectedUser.id,
        role,
        scope_type: scopeType,
        scope_id: scopeType === "platform" ? null : Number(scopeId),
      });
      if (requestId === grantRequest.current) {
        setGrantFeedback({
          text: `Роль выдана: ${selectedUser.display_name}`,
          kind: "success",
        });
      }
      await loadAdmins();
      if (query.trim()) setSearchResults(await api.roleUsers(query.trim()));
    } catch (reason) {
      if (requestId === grantRequest.current) {
        setGrantFeedback({
          text: reason instanceof Error ? reason.message : "Не удалось выдать роль. Попробуйте ещё раз.",
          kind: "error",
        });
      }
    } finally {
      if (requestId === grantRequest.current) setGranting(false);
    }
  };
  const revoke = async (assignmentId: number) => {
    try {
      await api.revokeRole(assignmentId);
      setRevokeTarget(undefined);
      setMessage("Роль отозвана и записана в аудит");
      await loadAdmins();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  const revokeLegacyRight = async (userId: number, right: string) => {
    try {
      await api.revokeLegacyRight(userId, right);
      setRevokeTarget(undefined);
      setMessage("Старое право отозвано и записано в аудит");
      await loadAdmins();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  const revokeLegacyAdmin = async (userId: number) => {
    try {
      await api.revokeLegacyAdmin(userId);
      setRevokeTarget(undefined);
      setMessage("Доступ к старой админке полностью отозван и записан в аудит");
      await loadAdmins();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  const recordReview = async () => {
    try {
      const result = await api.recordRoleReview(reviewNote);
      setReview(result);
      setReviewNote("");
      setMessage("Ревизия доступов зафиксирована в аудите.");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось зафиксировать ревизию",
      );
    }
  };
  const downloadRoles = async (filtered: boolean) => {
    try {
      const useScope = filtered ? scopeType : undefined;
      const useScopeId =
        filtered && scopeType !== "platform"
          ? Number(scopeId) || undefined
          : undefined;
      const blob = await api.roleExport(useScope, useScopeId);
      await saveBlob(
        blob,
        filtered
          ? `itam-roles-${scopeType}-${useScopeId || "all"}.csv`
          : "itam-roles-all.csv",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось выгрузить роли",
      );
    }
  };
  const roleLabels: Record<string, string> = {
    analyst: "Аналитик",
    external_consultant: "Внешний консультант",
    community_manager: "Менеджер сообщества",
    content_editor: "Редактор контента",
    media_editor: "Медиаредактор",
    course_admin: "Администратор курсов",
    course_editor: "Редактор курса",
    course_teacher: "Преподаватель курса",
    coworking_manager: "Ответственный за коворкинг",
    event_organizer: "Организатор",
    mentorship_manager: "Менеджер менторской программы",
    owner: "Владелец",
    platform_admin: "Администратор",
  };
  const legacyRightLabels: Record<string, string> = {
    acm_club: "ACM MISIS",
    ai_club: "AI Knowledge Club",
    coworking: "Коворкинг в боте",
    design_club: "Дизайн-клуб",
    digest: "Контент в боте",
    gamedev_club: "Геймдев-клуб",
    hack_club: "Хакатон-клуб",
    itam_broadcast: "Рассылки в боте",
    profiles: "Профили в боте",
    robot_club: "Клуб робототехники",
  };
  const scopeLabels: Record<string, string> = {
    campaign: "кампания",
    club: "клуб / программа",
    community: "сообщество",
    event: "мероприятие",
    platform: "вся платформа",
    series: "курс",
  };
  const selectPerson = (person: AdminUserSummary) => {
    setSelectedUser(person);
    setMessage(undefined);
    window.setTimeout(
      () =>
        document
          .getElementById("role-assignment")
          ?.scrollIntoView({ behavior: "smooth", block: "nearest" }),
      0,
    );
  };

  const personMeta = (person: AdminUserSummary) =>
    person.username
      ? `@${person.username}${person.educational_group ? ` · ${person.educational_group}` : ""}`
      : person.educational_group || `Telegram ID ${person.id}`;

  return (
    <>
      <div className="admin-heading access-heading">
        <div>
          <h2>Команда и роли</h2>
          <p>Сначала выберите человека, затем настройте его доступ.</p>
        </div>
        <div className="row-actions">
          <button
            className="secondary"
            type="button"
            onClick={() => void downloadRoles(false)}
          >
            <Icon name="external" />
            CSV ролей
          </button>
          <button
            className="secondary"
            type="button"
            onClick={() => setReviewOpen((value) => !value)}
          >
            <Icon name="check" />
            Ревизия
          </button>
        </div>
      </div>
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      {reviewOpen && review && (
        <section className="access-review">
          <div>
            <strong>Периодическая ревизия</strong>
            <small>
              {review.last_reviewed_at
                ? `Последняя: ${formatDateTime(review.last_reviewed_at)}`
                : "Ещё не проводилась"}{" "}
              · {review.active_assignment_count} активных назначений
            </small>
            {review.last_review_note && <p>{review.last_review_note}</p>}
          </div>
          <label>
            Комментарий
            <textarea
              value={reviewNote}
              onChange={(event) => setReviewNote(event.target.value)}
              placeholder="Что проверено и какие решения приняты"
            />
          </label>
          <button
            className="secondary"
            type="button"
            onClick={() => void recordReview()}
          >
            <Icon name="check" />
            Зафиксировать
          </button>
        </section>
      )}

      <section className="access-workbench" aria-label="Выдача доступа">
        <div className="people-picker">
          <div className="people-picker__heading">
            <div>
              <span className="step-number">1</span>
              <strong>Найдите человека</strong>
            </div>
            <small>
              Можно искать по имени, username, группе или Telegram ID.
            </small>
          </div>
          <label className="search-field access-search">
            <Icon name="search" />
            <span className="visually-hidden">Найти человека</span>
            <input
              autoComplete="off"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Начните вводить имя или @username"
            />
          </label>
          <div className="people-results" aria-live="polite">
            {!query.trim() && (
              <div className="picker-placeholder">
                <Icon name="search" />
                <span>
                  <strong>Результаты появятся здесь</strong>
                  <small>
                    Выбранный человек сразу откроется в соседней форме.
                  </small>
                </span>
              </div>
            )}
            {query.trim() && searching && (
              <LoadingState label="Ищем человека…" />
            )}
            {query.trim() &&
              !searching &&
              searchResults.map((person) => (
                <button
                  aria-pressed={selectedUser?.id === person.id}
                  className={`person-result${selectedUser?.id === person.id ? " person-result--selected" : ""}`}
                  key={person.id}
                  type="button"
                  onClick={() => selectPerson(person)}
                >
                  <span className="user-avatar" aria-hidden="true">
                    {person.display_name.slice(0, 1).toUpperCase()}
                    {person.photo_url && (
                      <img
                        src={person.photo_url}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        referrerPolicy="no-referrer"
                        onError={(event) => {
                          event.currentTarget.style.display = "none";
                        }}
                      />
                    )}
                  </span>
                  <span>
                    <strong>{person.display_name}</strong>
                    <small>{personMeta(person)}</small>
                  </span>
                  <span className="person-result__action">
                    {selectedUser?.id === person.id ? "Выбран" : "Выбрать"}
                  </span>
                </button>
              ))}
            {query.trim() && !searching && !searchResults.length && (
              <div className="picker-placeholder">
                <Icon name="search" />
                <span>
                  <strong>Никого не нашли</strong>
                  <small>Проверьте запрос или используйте Telegram ID.</small>
                </span>
              </div>
            )}
          </div>
        </div>

        <form
          className="assignment-panel"
          id="role-assignment"
          onSubmit={(event) => void grant(event)}
        >
          <div className="people-picker__heading">
            <div>
              <span className="step-number">2</span>
              <strong>Настройте доступ</strong>
            </div>
            <small>
              Роль можно добавить, не изменяя уже существующие права.
            </small>
          </div>
          {selectedUser ? (
            <>
              <div className="selected-person">
                <span className="user-avatar" aria-hidden="true">
                  {selectedUser.display_name.slice(0, 1).toUpperCase()}
                  {selectedUser.photo_url && (
                    <img
                      src={selectedUser.photo_url}
                      alt=""
                      loading="lazy"
                      decoding="async"
                      referrerPolicy="no-referrer"
                      onError={(event) => {
                        event.currentTarget.style.display = "none";
                      }}
                    />
                  )}
                </span>
                <span>
                  <strong>{selectedUser.display_name}</strong>
                  <small>{personMeta(selectedUser)}</small>
                </span>
                <button
                  type="button"
                  onClick={() => setSelectedUser(undefined)}
                >
                  Сменить
                </button>
              </div>
              <label>
                Роль
                <select
                  value={role}
                  onChange={(event) => chooseRole(event.target.value)}
                >
                  <option value="event_organizer">
                    Организатор мероприятия
                  </option>
                  <option value="course_teacher">Преподаватель курса</option>
                  <option value="course_admin">Администратор курсов</option>
                  <option value="mentorship_manager">
                    Менеджер менторской программы
                  </option>
                  <option value="coworking_manager">
                    Ответственный за коворкинг
                  </option>
                  <option value="course_editor">Редактор курса</option>
                  <option value="content_editor">Редактор контента</option>
                  <option value="media_editor">Медиаредактор</option>
                  <option value="analyst">Аналитик</option>
                  <option value="external_consultant">Внешний консультант</option>
                  <option value="community_manager">Менеджер сообщества</option>
                  <option value="platform_admin">
                    Администратор платформы
                  </option>
                  <option value="owner">Владелец</option>
                </select>
              </label>
              <label>
                Область доступа
                <select
                  disabled={
                    role === "external_consultant" ||
                    role === "coworking_manager" ||
                    role === "mentorship_manager" ||
                    role === "media_editor" ||
                    role === "course_teacher" ||
                    role === "course_admin" ||
                    role === "owner" ||
                    role === "platform_admin"
                  }
                  value={scopeType}
                  onChange={(event) => setScopeType(event.target.value)}
                >
                  <option value="event">Конкретное мероприятие</option>
                  <option value="series">Курс / серия</option>
                  <option value="campaign">Кампания</option>
                  <option value="club">Клуб / программа</option>
                  <option value="community">Всё сообщество</option>
                  <option value="platform">Вся платформа</option>
                </select>
              </label>
              {scopeType !== "platform" && (
                <label>
                  {scopeLabels[scopeType] || "Объект"}
                  <select
                    required
                    value={scopeId}
                    onChange={(event) => setScopeId(event.target.value)}
                    disabled={
                      role === "external_consultant" ||
                      role === "coworking_manager" ||
                      role === "mentorship_manager" ||
                      role === "media_editor" ||
                      role === "course_admin" ||
                      !scopeOptions.length
                    }
                  >
                    <option value="" disabled>
                      {scopeOptions.length
                        ? "Выберите объект"
                        : "Нет доступных объектов"}
                    </option>
                    {scopeOptions.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.title}
                      </option>
                    ))}
                  </select>
                  <small>
                    {role === "external_consultant"
                      ? "Сводная аналитика и статистика сбоев. Назначается отдельной учётной записи."
                      : role === "coworking_manager"
                      ? "Доступ только к управлению коворкингом сообщества ITAM."
                      : role === "mentorship_manager"
                        ? "Получает все новые заявки и управляет менторской программой."
                        : role === "media_editor"
                          ? "Создаёт короткие ссылки в Telegram-боте."
                          : role === "course_teacher"
                            ? "Может редактировать только выбранный курс, его занятия и сообщения участникам."
                            : role === "course_admin"
                              ? "Может создавать и управлять всеми курсами сообщества."
                              : "Права будут действовать только в выбранной области."}
                  </small>
                </label>
              )}
              {(role === "owner" || role === "platform_admin") && (
                <div className="audience-warning">
                  <Icon name="lock" />
                  <span>
                    <strong>Доступ ко всей платформе</strong>
                    <small>Проверьте человека и роль перед сохранением.</small>
                  </span>
                </div>
              )}
              <div className="assignment-feedback" role="status" aria-live="polite" aria-atomic="true">
                <span className="assignment-feedback__reserve" aria-hidden="true">
                  {`Роль выдана: ${selectedUser.display_name}`}
                </span>
                {grantFeedback && (
                  <span className={`assignment-feedback__message assignment-feedback__message--${grantFeedback.kind}`}>
                    {grantFeedback.text}
                  </span>
                )}
              </div>
              <button
                className="primary"
                disabled={granting || (scopeType !== "platform" && !scopeId)}
                type="submit"
              >
                <Icon name="plus" />
                {granting ? "Выдаём роль…" : "Выдать роль"}
              </button>
              <button
                className="secondary"
                disabled={scopeType !== "platform" && !scopeId}
                type="button"
                onClick={() => void downloadRoles(true)}
              >
                <Icon name="external" />
                CSV этой области
              </button>
            </>
          ) : (
            <div className="assignment-placeholder">
              <Icon name="users" />
              <strong>Человек ещё не выбран</strong>
              <span>Нажмите «Выбрать» в результатах поиска слева.</span>
            </div>
          )}
        </form>
      </section>

      <SectionHeading
        title="Действующие администраторы"
        caption={`${admins.length} человек · бот и Mini App`}
      />
      <div className="admin-list">
        {admins.map((item) => {
          const legacyAdminKey = `legacy-admin:${item.id}`;
          const isCurrent = item.is_current || item.id === currentUserId;
          return (
            <article className="admin-row role-row" key={item.id}>
              <div>
                <span className="user-avatar" aria-hidden="true">
                  {item.display_name.slice(0, 1).toUpperCase()}
                  {item.photo_url && (
                    <img
                      src={item.photo_url}
                      alt=""
                      loading="lazy"
                      decoding="async"
                      referrerPolicy="no-referrer"
                      onError={(event) => {
                        event.currentTarget.style.display = "none";
                      }}
                    />
                  )}
                </span>
                <span className="role-row__identity">
                  <strong>{item.display_name}</strong>
                  <small>{personMeta(item)}</small>
                </span>
                <button
                  className="role-row__add"
                  type="button"
                  onClick={() => selectPerson(item)}
                >
                  <Icon name="plus" size={15} />
                  Добавить роль
                </button>
                <div className="role-pills">
                  {item.is_bot_admin && (
                    <span className="role-pill role-pill--legacy">
                      <span>
                        <strong>Администратор бота</strong>
                        <small>
                          {isCurrent
                            ? "ваш действующий доступ"
                            : "все права старой админки"}
                        </small>
                      </span>
                      {!isCurrent &&
                        (revokeTarget === legacyAdminKey ? (
                          <span className="role-pill__confirm">
                            <button
                              className="danger-button"
                              type="button"
                              onClick={() => void revokeLegacyAdmin(item.id)}
                            >
                              Отозвать всё
                            </button>
                            <button
                              type="button"
                              onClick={() => setRevokeTarget(undefined)}
                            >
                              Нет
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            aria-label="Полностью отозвать доступ к старой админке"
                            onClick={() => setRevokeTarget(legacyAdminKey)}
                          >
                            <Icon name="close" size={16} />
                          </button>
                        ))}
                    </span>
                  )}
                  {Array.from(new Set(item.legacy_rights)).map((right) => {
                    const key = `legacy:${item.id}:${right}`;
                    return (
                      <span className="role-pill role-pill--legacy" key={key}>
                        <span>
                          <strong>{legacyRightLabels[right] || right}</strong>
                          <small>право старой админки</small>
                        </span>
                        {!isCurrent &&
                          (revokeTarget === key ? (
                            <span className="role-pill__confirm">
                              <button
                                className="danger-button"
                                type="button"
                                onClick={() =>
                                  void revokeLegacyRight(item.id, right)
                                }
                              >
                                Отозвать
                              </button>
                              <button
                                type="button"
                                onClick={() => setRevokeTarget(undefined)}
                              >
                                Нет
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              aria-label={`Отозвать старое право ${legacyRightLabels[right] || right}`}
                              onClick={() => setRevokeTarget(key)}
                            >
                              <Icon name="close" size={16} />
                            </button>
                          ))}
                      </span>
                    );
                  })}
                  {item.roles.map((assignment) => {
                    const key = `role:${assignment.id}`;
                    const protectedSelf =
                      isCurrent &&
                      ["owner", "platform_admin"].includes(assignment.role);
                    return (
                      <span className="role-pill" key={assignment.id}>
                        <span>
                          <strong>
                            {roleLabels[assignment.role] || assignment.role}
                          </strong>
                          <small>
                            {scopeLabels[assignment.scope_type] ||
                              assignment.scope_type}
                            {assignment.scope_id
                              ? ` · ${assignment.scope_id}`
                              : ""}
                            {protectedSelf ? " · ваш доступ" : ""}
                          </small>
                        </span>
                        {!protectedSelf &&
                          (revokeTarget === key ? (
                            <span className="role-pill__confirm">
                              <button
                                className="danger-button"
                                type="button"
                                onClick={() => void revoke(assignment.id)}
                              >
                                Отозвать
                              </button>
                              <button
                                type="button"
                                onClick={() => setRevokeTarget(undefined)}
                              >
                                Нет
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              aria-label={`Отозвать роль ${roleLabels[assignment.role] || assignment.role}`}
                              onClick={() => setRevokeTarget(key)}
                            >
                              <Icon name="close" size={16} />
                            </button>
                          ))}
                      </span>
                    );
                  })}
                </div>
              </div>
            </article>
          );
        })}
      </div>
      {!admins.length && (
        <EmptyState
          icon="admin"
          title="Администраторов пока нет"
          text="Найдите человека выше и выдайте ему роль."
        />
      )}
    </>
  );
}
