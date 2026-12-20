import { useEffect, useState } from "react";
import { adminApi as api } from "./api";
import { MarkdownContent } from "../MarkdownContent";
import type { AttributionCatalog, AdminClubPageMember, ClubMemberCandidate, Campaign, KnowledgeArticle, KnowledgeArticleSummary, KnowledgeSection, Series } from "../types";
import { EmptyState, Icon, LoadingState, SectionHeading, StatusPill } from "../ui";
import { AttributionFields, ImageUploadField, slugify, useUnsavedChangesGuard } from "./shared";
import { EventCreator } from "./EventCreators";
import { CourseCreator } from "./CoursesDomain";
import { MentoringManager } from "./MentoringManager";

function ArticleEditor({
  articleId,
  campaigns,
  series,
  canCreateEvents,
  onClose,
  onSaved,
  onEventCreated,
}: {
  articleId: number;
  campaigns: Campaign[];
  series: Series[];
  canCreateEvents: boolean;
  onClose: () => void;
  onSaved: (article: KnowledgeArticle) => void;
  onEventCreated: () => void;
}) {
  const [article, setArticle] = useState<KnowledgeArticle>();
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [body, setBody] = useState("");
  const [coverImageUrl, setCoverImageUrl] = useState("");
  const [catalogVisible, setCatalogVisible] = useState(true);
  const [status, setStatus] = useState("draft");
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const [attributionCatalog, setAttributionCatalog] =
    useState<AttributionCatalog>();
  const [origin, setOrigin] = useState("unknown");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  const isDirty = Boolean(
    article &&
      (title !== article.title ||
        summary !== article.summary ||
        body !== article.body ||
        coverImageUrl !== (article.cover_image_url || "") ||
        catalogVisible !== article.catalog_visible ||
        status !== article.status),
  );
  useUnsavedChangesGuard(isDirty && !busy);

  useEffect(() => {
    void Promise.all([api.adminArticle(articleId), api.attributionCatalog()])
      .then(([item, catalog]) => {
        setArticle(item);
        setAttributionCatalog(catalog);
        setTitle(item.title);
        setSummary(item.summary);
        setBody(item.body);
        setCoverImageUrl(item.cover_image_url || "");
        setCatalogVisible(item.catalog_visible);
        setStatus(item.status);
        setOrigin(item.attribution.activity_origin);
        setActivityTypeId(
          item.attribution.activity_type_id
            ? String(item.attribution.activity_type_id)
            : "",
        );
        setSemesterId(
          item.attribution.semester_id
            ? String(item.attribution.semester_id)
            : "",
        );
        setLeadClubId(
          item.attribution.lead_club_id
            ? String(item.attribution.lead_club_id)
            : "",
        );
        setParticipatingClubIds(item.attribution.participating_club_ids);
        setPartnerIds(item.attribution.partner_ids);
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить материал",
        ),
      );
  }, [articleId]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateArticle(articleId, {
        title,
        summary,
        body,
        cover_image_url: coverImageUrl || null,
        catalog_visible: catalogVisible,
        status,
        activity_origin: origin,
        activity_type_id: activityTypeId ? Number(activityTypeId) : null,
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: leadClubId ? Number(leadClubId) : null,
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
      });
      setArticle(updated);
      onSaved(updated);
      setMessage("Изменения опубликованы в Mini App и на info.itatmisis.ru");
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить материал",
      );
    } finally {
      setBusy(false);
    }
  };

  if (!article)
    return (
      <div className="content-editor">
        <button className="back" onClick={onClose} type="button">
          <Icon name="arrow" />К списку
        </button>
        {message ? (
          <p className="form-message error-text" role="alert">
            {message}
          </p>
        ) : (
          <LoadingState label="Загружаем материал…" />
        )}
      </div>
    );

  const selectedClub =
    article.article_type === "club"
      ? attributionCatalog?.units.find((unit) => unit.id === Number(leadClubId))
      : undefined;

  return (
    <div className="content-editor">
      <button className="back" onClick={onClose} type="button">
        <Icon name="arrow" />К списку материалов
      </button>
      <form className="admin-form" onSubmit={(event) => void save(event)}>
        <div className="content-editor__heading">
          <div>
            <span className="eyebrow">{article.slug}</span>
            <h2>{article.title}</h2>
          </div>
          <StatusPill tone={status === "published" ? "success" : "neutral"}>
            {status === "published"
              ? "Опубликован"
              : status === "draft"
                ? "Черновик"
                : "Архив"}
          </StatusPill>
        </div>
        {article.article_type !== "club" && (
          <AttributionFields
            catalog={attributionCatalog}
            origin={origin}
            setOrigin={setOrigin}
            activityTypeId={activityTypeId}
            setActivityTypeId={setActivityTypeId}
            semesterId={semesterId}
            setSemesterId={setSemesterId}
            leadClubId={leadClubId}
            setLeadClubId={setLeadClubId}
            participatingClubIds={participatingClubIds}
            setParticipatingClubIds={setParticipatingClubIds}
            partnerIds={partnerIds}
            setPartnerIds={setPartnerIds}
          />
        )}
        <label>
          Название
          <input
            required
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <label>
          Краткое описание
          <textarea
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
          />
          <small>Показывается на карточке каталога.</small>
        </label>
        <ImageUploadField
          label="Обложка"
          value={coverImageUrl}
          onChange={setCoverImageUrl}
          hint="Иллюстрация появится в каталоге и внутри материала · до 8 МБ"
        />
        <div className="form-grid">
          <label>
            Публикация
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="draft">Черновик</option>
              <option value="published">Опубликован</option>
              <option value="archived">Архив</option>
            </select>
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={catalogVisible}
              onChange={(event) => setCatalogVisible(event.target.checked)}
            />
            Показывать карточку в каталоге
          </label>
        </div>
        <label>
          Полный текст в Markdown
          <textarea
            className="large-textarea content-markdown-input"
            value={body}
            onChange={(event) => setBody(event.target.value)}
          />
          <small>
            Поддерживаются заголовки, списки, ссылки, изображения, цитаты и
            таблицы.
          </small>
        </label>
        <button
          className="secondary secondary--fit"
          type="button"
          onClick={() => setPreview((value) => !value)}
        >
          <Icon name="compass" />
          {preview ? "Скрыть предпросмотр" : "Показать предпросмотр"}
        </button>
        {preview && (
          <article className="content-preview">
            {coverImageUrl && (
              <img className="knowledge-cover" src={coverImageUrl} alt="" />
            )}
            <h1>{title}</h1>
            {summary && <p className="knowledge-lead">{summary}</p>}
            <MarkdownContent>{body}</MarkdownContent>
          </article>
        )}
        <button className="primary" disabled={busy} type="submit">
          <Icon name="check" />
          {busy ? "Сохраняем…" : "Сохранить материал"}
        </button>
        {message && (
          <p className="form-message" role="status">
            {message}
          </p>
        )}
      </form>
      {canCreateEvents && selectedClub && (
        <EventCreator
          campaigns={campaigns}
          series={series}
          presetClub={{ id: selectedClub.id, title: selectedClub.title }}
          onCreated={onEventCreated}
        />
      )}
    </div>
  );
}

export function ClubTeamsManager() {
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [clubId, setClubId] = useState("");
  const [members, setMembers] = useState<AdminClubPageMember[]>([]);
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<ClubMemberCandidate[]>([]);
  const [selected, setSelected] = useState<ClubMemberCandidate>();
  const [title, setTitle] = useState("");
  const [sortOrder, setSortOrder] = useState(100);
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<AdminClubPageMember>();
  const [message, setMessage] = useState<string>();

  const clubs = (catalog?.units || []).filter(
    (unit) => unit.unit_type === "club",
  );
  const loadMembers = async (targetClubId: number) => {
    try {
      setMembers(await api.adminClubMembers(targetClubId));
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось загрузить команду клуба",
      );
    }
  };

  useEffect(() => {
    void api
      .attributionCatalog()
      .then((value) => {
        setCatalog(value);
        const first = value.units.find((unit) => unit.unit_type === "club");
        if (first) setClubId(String(first.id));
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить клубы",
        ),
      );
  }, []);

  useEffect(() => {
    const value = Number(clubId);
    setSelected(undefined);
    setQuery("");
    setCandidates([]);
    setRemoveTarget(undefined);
    if (value) void loadMembers(value);
  }, [clubId]);

  useEffect(() => {
    const normalized = query.trim();
    if (!normalized) {
      setCandidates([]);
      setSearching(false);
      return;
    }
    let active = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      void api
        .clubMemberCandidates(normalized)
        .then((items) => {
          if (active) setCandidates(items);
        })
        .catch((reason) => {
          if (active)
            setMessage(
              reason instanceof Error
                ? reason.message
                : "Не удалось найти человека",
            );
        })
        .finally(() => {
          if (active) setSearching(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query]);

  const choose = (candidate: ClubMemberCandidate) => {
    const current = members.find(
      (member) => member.user_id === candidate.user_id,
    );
    setSelected(candidate);
    setTitle(current?.title || "");
    setSortOrder(current?.sort_order ?? 100);
    setMessage(undefined);
  };

  const edit = (member: AdminClubPageMember) => {
    choose({
      user_id: member.user_id,
      display_name: member.display_name,
      username: member.username,
      photo_url: member.photo_url,
      educational_group: member.educational_group,
      public_profile: member.public_profile,
      visibility_decided: member.visibility_decided,
    });
    setQuery(member.display_name);
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selected || !clubId) return;
    setBusy(true);
    try {
      await api.saveClubMember(
        Number(clubId),
        selected.user_id,
        title.trim(),
        sortOrder,
      );
      await loadMembers(Number(clubId));
      setMessage(`${selected.display_name} добавлен на страницу клуба`);
      setSelected(undefined);
      setQuery("");
      setCandidates([]);
      setTitle("");
      setSortOrder(100);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось сохранить участника",
      );
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!removeTarget || !clubId) return;
    setBusy(true);
    try {
      await api.removeClubMember(Number(clubId), removeTarget.user_id);
      await loadMembers(Number(clubId));
      setMessage(`${removeTarget.display_name} убран со страницы клуба`);
      setRemoveTarget(undefined);
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось убрать участника",
      );
    } finally {
      setBusy(false);
    }
  };

  const personMeta = (person: ClubMemberCandidate | AdminClubPageMember) =>
    person.username
      ? `@${person.username}${person.educational_group ? ` · ${person.educational_group}` : ""}`
      : person.educational_group || `Telegram ID ${person.user_id}`;

  return (
    <>
      <SectionHeading
        title="Команды клубов"
        caption="Руководители и другие участники с любыми должностями"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <label className="admin-select-card">
        Клуб
        <select
          value={clubId}
          onChange={(event) => setClubId(event.target.value)}
        >
          <option value="" disabled>
            Выберите клуб
          </option>
          {clubs.map((club) => (
            <option key={club.id} value={club.id}>
              {club.title}
            </option>
          ))}
        </select>
      </label>
      {clubId && (
        <section className="club-team-admin">
          <div className="people-picker">
            <div className="people-picker__heading">
              <div>
                <span className="step-number">1</span>
                <strong>Найдите человека</strong>
              </div>
              <small>Можно выбрать любого пользователя бота.</small>
            </div>
            <label className="search-field access-search">
              <Icon name="search" />
              <span className="visually-hidden">Найти участника клуба</span>
              <input
                autoComplete="off"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Имя, @username, группа или Telegram ID"
              />
            </label>
            <div className="people-results" aria-live="polite">
              {!query.trim() && (
                <div className="picker-placeholder">
                  <Icon name="search" />
                  <span>
                    <strong>Начните поиск</strong>
                    <small>Результаты появятся прямо под полем.</small>
                  </span>
                </div>
              )}
              {query.trim() && searching && (
                <LoadingState label="Ищем человека…" />
              )}
              {query.trim() &&
                !searching &&
                candidates.map((candidate) => (
                  <button
                    aria-pressed={selected?.user_id === candidate.user_id}
                    className={`person-result${selected?.user_id === candidate.user_id ? " person-result--selected" : ""}`}
                    key={candidate.user_id}
                    type="button"
                    onClick={() => choose(candidate)}
                  >
                    <span className="user-avatar" aria-hidden="true">
                      {candidate.display_name.slice(0, 1).toUpperCase()}
                      {candidate.photo_url && (
                        <img
                          src={candidate.photo_url}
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
                      <strong>{candidate.display_name}</strong>
                      <small>{personMeta(candidate)}</small>
                    </span>
                    <span className="person-result__action">
                      {selected?.user_id === candidate.user_id
                        ? "Выбран"
                        : "Выбрать"}
                    </span>
                  </button>
                ))}
              {query.trim() && !searching && !candidates.length && (
                <div className="picker-placeholder">
                  <Icon name="search" />
                  <span>
                    <strong>Никого не нашли</strong>
                    <small>Проверьте написание или Telegram ID.</small>
                  </span>
                </div>
              )}
            </div>
          </div>
          <form
            className="assignment-panel club-position-form"
            onSubmit={(event) => void save(event)}
          >
            <div className="people-picker__heading">
              <div>
                <span className="step-number">2</span>
                <strong>Укажите должность</strong>
              </div>
              <small>
                Например: руководитель, дизайнер, куратор или технический лидер.
              </small>
            </div>
            {selected ? (
              <>
                <div className="selected-person">
                  <span className="user-avatar" aria-hidden="true">
                    {selected.display_name.slice(0, 1).toUpperCase()}
                    {selected.photo_url && (
                      <img
                        src={selected.photo_url}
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
                    <strong>{selected.display_name}</strong>
                    <small>{personMeta(selected)}</small>
                  </span>
                  <button type="button" onClick={() => setSelected(undefined)}>
                    Сменить
                  </button>
                </div>
                {(!selected.visibility_decided || !selected.public_profile) && (
                  <div className="audience-warning">
                    <Icon name="lock" />
                    <span>
                      <strong>Профиль пока не публичный</strong>
                      <small>
                        Должность сохранится, но появится на странице клуба
                        только после согласия пользователя.
                      </small>
                    </span>
                  </div>
                )}
                <label>
                  Должность
                  <input
                    required
                    minLength={2}
                    maxLength={100}
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="Например, руководитель клуба"
                  />
                </label>
                <label>
                  Порядок
                  <input
                    required
                    type="number"
                    min={0}
                    max={10000}
                    value={sortOrder}
                    onChange={(event) =>
                      setSortOrder(Number(event.target.value))
                    }
                  />
                  <small>Меньшее число показывается выше.</small>
                </label>
                <button
                  className="primary"
                  disabled={busy || title.trim().length < 2}
                  type="submit"
                >
                  <Icon name="check" />
                  {busy ? "Сохраняем…" : "Сохранить на странице"}
                </button>
              </>
            ) : (
              <div className="assignment-placeholder">
                <Icon name="users" />
                <strong>Человек ещё не выбран</strong>
                <span>Выберите его в результатах поиска слева.</span>
              </div>
            )}
          </form>
        </section>
      )}
      <SectionHeading
        title="Сейчас на странице"
        caption={`${members.length} ${members.length === 1 ? "человек" : "человека"}`}
      />
      <div className="admin-list">
        {members.map((member) => (
          <article
            className="admin-row club-admin-member"
            key={member.assignment_id}
          >
            <span className="user-avatar" aria-hidden="true">
              {member.display_name.slice(0, 1).toUpperCase()}
              {member.photo_url && (
                <img
                  src={member.photo_url}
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
            <div>
              <strong>{member.display_name}</strong>
              <small>
                {member.title} · {personMeta(member)}
              </small>
              {(!member.visibility_decided || !member.public_profile) && (
                <span className="visibility-status">
                  <Icon name="lock" size={13} />
                  Скрыт до согласия пользователя
                </span>
              )}
            </div>
            <div className="row-actions">
              <button type="button" onClick={() => edit(member)}>
                Изменить
              </button>
              <button
                className="button-danger-subtle"
                type="button"
                onClick={() => setRemoveTarget(member)}
              >
                Убрать
              </button>
            </div>
          </article>
        ))}
      </div>
      {!members.length && (
        <EmptyState
          icon="users"
          title="Команда ещё не указана"
          text="Найдите первого участника и добавьте его должность."
        />
      )}
      {removeTarget && (
        <div className="confirm-panel confirm-panel--danger" role="alert">
          <span className="confirm-panel__icon">
            <Icon name="users" />
          </span>
          <div>
            <strong>Убрать {removeTarget.display_name}?</strong>
            <p>
              Человек и должность исчезнут со страницы клуба. Профиль
              пользователя не изменится.
            </p>
            <div className="confirm-panel__actions">
              <button
                className="danger-button"
                disabled={busy}
                onClick={() => void remove()}
                type="button"
              >
                Убрать со страницы
              </button>
              <button
                className="ghost-button"
                disabled={busy}
                onClick={() => setRemoveTarget(undefined)}
                type="button"
              >
                Отмена
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export function ContentManager({
  campaigns,
  series,
  canCreateEvents,
  canManageMaterials,
  canManageMentors,
  onEventCreated,
}: {
  campaigns: Campaign[];
  series: Series[];
  canCreateEvents: boolean;
  canManageMaterials: boolean;
  canManageMentors: boolean;
  onEventCreated: () => void;
}) {
  const [contentCategory, setContentCategory] = useState<"materials" | "mentors">(
    canManageMaterials ? "materials" : "mentors",
  );
  const [sections, setSections] = useState<KnowledgeSection[]>([]);
  const [articles, setArticles] = useState<KnowledgeArticleSummary[]>([]);
  const [selectedArticleId, setSelectedArticleId] = useState<number>();
  const [sectionId, setSectionId] = useState<number>();
  const [type, setType] = useState("help");
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [summary, setSummary] = useState("");
  const [body, setBody] = useState("");
  const [coverImageUrl, setCoverImageUrl] = useState("");
  const [catalogVisible, setCatalogVisible] = useState(true);
  const [link, setLink] = useState("");
  const [message, setMessage] = useState<string>();
  const [attributionCatalog, setAttributionCatalog] =
    useState<AttributionCatalog>();
  const [origin, setOrigin] = useState("own");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  const load = () => {
    if (!canManageMaterials) return;
    void Promise.all([
      api.adminSections(),
      api.adminArticles(),
      api.attributionCatalog(),
    ])
      .then(([sectionItems, articleItems, catalog]) => {
        setSections(sectionItems);
        setSectionId((current) => current || sectionItems[0]?.id);
        setArticles(articleItems);
        setAttributionCatalog(catalog);
        if (catalog.units.length === 1)
          setLeadClubId(String(catalog.units[0].id));
        setActivityTypeId(
          (current) =>
            current ||
            String(
              catalog.activity_types.find(
                (item) => item.slug === "educational-material",
              )?.id || "",
            ),
        );
        setSemesterId(
          (current) =>
            current ||
            String(
              catalog.semesters.find((item) => item.status === "active")?.id ||
                "",
            ),
        );
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить контент",
        ),
      );
  };
  useEffect(load, [canManageMaterials]);
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!sectionId) return;
    try {
      await api.createArticle({
        section_id: sectionId,
        slug,
        article_type: type,
        title,
        summary,
        body,
        cover_image_url: coverImageUrl || null,
        catalog_visible: catalogVisible,
        status: "published",
        activity_origin: origin,
        activity_type_id: Number(activityTypeId),
        semester_id: semesterId ? Number(semesterId) : null,
        lead_club_id: Number(leadClubId),
        participating_club_ids: participatingClubIds,
        partner_ids: partnerIds,
        links: link
          ? [
              {
                label: "Подробнее",
                url: link,
                link_type: "external",
                sort_order: 0,
              },
            ]
          : [],
      });
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setSummary("");
      setBody("");
      setCoverImageUrl("");
      setCatalogVisible(true);
      setLink("");
      setMessage("Материал опубликован в Mini App и на info.itatmisis.ru");
      load();
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Ошибка");
    }
  };
  if (contentCategory === "mentors")
    return (
      <>
        <SectionHeading
          title="Контент"
          caption="Управляйте материалами и каталогом менторов по отдельности"
        />
        <div className="chips admin-filter-chips content-category-tabs" role="tablist" aria-label="Категория контента">
          {canManageMaterials && <button className="chip" onClick={() => setContentCategory("materials")} role="tab" aria-selected={false} type="button">Материалы</button>}
          <button className="chip chip--active" role="tab" aria-selected={true} type="button">Менторы</button>
        </div>
        <MentoringManager canEdit={canManageMentors} canReview={false} mode="catalog" />
      </>
    );
  if (selectedArticleId)
    return (
      <ArticleEditor
        articleId={selectedArticleId}
        campaigns={campaigns}
        series={series}
        canCreateEvents={canCreateEvents}
        onEventCreated={onEventCreated}
        onClose={() => setSelectedArticleId(undefined)}
        onSaved={(updated) =>
          setArticles((items) =>
            items.map((item) => (item.id === updated.id ? updated : item)),
          )
        }
      />
    );
  return (
    <>
      <SectionHeading
        title="Контент"
        caption="Материалы для приложения и info.itatmisis.ru"
      />
      {canManageMentors && (
        <div className="chips admin-filter-chips content-category-tabs" role="tablist" aria-label="Категория контента">
          <button className="chip chip--active" role="tab" aria-selected={true} type="button">Материалы</button>
          <button className="chip" onClick={() => setContentCategory("mentors")} role="tab" aria-selected={false} type="button">Менторы</button>
        </div>
      )}
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <CourseCreator sections={sections} catalog={attributionCatalog} />
      <details className="admin-disclosure">
        <summary>
          <span className="admin-disclosure__icon">
            <Icon name="book" />
          </span>
          <span>
            <strong>Новый материал</strong>
            <small>Клуб, возможность, справка или страница «О нас»</small>
          </span>
          <Icon className="admin-disclosure__chevron" name="chevron" />
        </summary>
        <form
          className="admin-form admin-form--inside"
          onSubmit={(event) => void create(event)}
        >
          <AttributionFields
            catalog={attributionCatalog}
            origin={origin}
            setOrigin={setOrigin}
            activityTypeId={activityTypeId}
            setActivityTypeId={setActivityTypeId}
            semesterId={semesterId}
            setSemesterId={setSemesterId}
            leadClubId={leadClubId}
            setLeadClubId={setLeadClubId}
            participatingClubIds={participatingClubIds}
            setParticipatingClubIds={setParticipatingClubIds}
            partnerIds={partnerIds}
            setPartnerIds={setPartnerIds}
          />
          <div className="form-grid">
            <label>
              Раздел
              <select
                value={sectionId}
                onChange={(event) => setSectionId(Number(event.target.value))}
              >
                {sections.map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Тип
              <select
                value={type}
                onChange={(event) => setType(event.target.value)}
              >
                <option value="club">Клуб</option>
                <option value="course">Курс</option>
                <option value="opportunity">Возможность</option>
                <option value="about">О нас</option>
                <option value="help">Справка</option>
              </select>
            </label>
          </div>
          <label>
            Название
            <input
              required
              value={title}
              onChange={(event) => {
                setTitle(event.target.value);
                if (!slugTouched) setSlug(slugify(event.target.value));
              }}
            />
          </label>
          <label>
            Адрес материала
            <input
              required
              pattern="[a-z0-9][a-z0-9-]+"
              value={slug}
              onChange={(event) => {
                setSlug(event.target.value);
                setSlugTouched(true);
              }}
            />
          </label>
          <label>
            Краткое описание
            <textarea
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
            />
            <small>Показывается на карточке каталога.</small>
          </label>
          <ImageUploadField
            label="Обложка"
            value={coverImageUrl}
            onChange={setCoverImageUrl}
          />
          <label>
            Полный текст в Markdown
            <textarea
              className="large-textarea"
              value={body}
              onChange={(event) => setBody(event.target.value)}
            />
            <small>
              Заголовки, списки, ссылки, изображения, цитаты и таблицы.
            </small>
          </label>
          <label>
            Дополнительная внешняя ссылка
            <input
              type="url"
              value={link}
              onChange={(event) => setLink(event.target.value)}
              placeholder="https://..."
            />
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={catalogVisible}
              onChange={(event) => setCatalogVisible(event.target.checked)}
            />
            Показывать карточку в каталоге
          </label>
          <button className="primary" type="submit">
            <Icon name="send" />
            Опубликовать материал
          </button>
        </form>
      </details>
      <SectionHeading title="Материалы" caption={`${articles.length} в CMS`} />
      <div className="admin-list content-list">
        {articles.map((article) => (
          <button
            className={`content-list__item${article.article_type === "club" ? " content-list__item--logo" : ""}`}
            key={article.id}
            onClick={() => setSelectedArticleId(article.id)}
            type="button"
          >
            {article.cover_image_url ? (
              <img src={article.cover_image_url} alt="" loading="lazy" />
            ) : (
              <span className="content-list__placeholder">
                <Icon name="book" />
              </span>
            )}
            <span>
              <strong>{article.title}</strong>
              <small>{article.summary || article.slug}</small>
            </span>
            <StatusPill
              tone={article.status === "published" ? "success" : "neutral"}
            >
              {article.status === "published"
                ? article.catalog_visible
                  ? "В каталоге"
                  : "По ссылке"
                : article.status === "draft"
                  ? "Черновик"
                  : "Архив"}
            </StatusPill>
            <Icon name="chevron" size={16} />
          </button>
        ))}
      </div>
    </>
  );
}
