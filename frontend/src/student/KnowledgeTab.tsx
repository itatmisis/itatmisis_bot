import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api";
import { ChunkErrorBoundary } from "../ChunkErrorBoundary";
import { filterOpportunitiesCourses } from "../studentHelpers";
import { acquireTelegramBackButton, hapticNotification, hapticSelection } from "../telegram";
import type {
  ClubPageMember,
  KnowledgeArticle,
  KnowledgeArticleSummary,
  KnowledgeSection,
  PublicMemberProfile,
  Series,
} from "../types";
import { EmptyState, Icon, type IconName, LoadingState, SectionHeading, StatusPill } from "../ui";
import { MentorsView } from "./MentorsView";
import { PeopleView, PublicMemberDetail } from "./PeopleView";
import { knowledgeHistoryDepth, knowledgeHistoryState, MemberAvatar } from "./shared";

const MarkdownContent = lazy(() =>
  import("../MarkdownContent").then((module) => ({ default: module.MarkdownContent })),
);

const knowledgeIcons: Record<KnowledgeArticleSummary["article_type"], IconName> = {
  about: "sparkles",
  club: "users",
  course: "book",
  help: "book",
  opportunity: "compass"
};

const knowledgeSectionMeta: Record<string, { label: string; description: string }> = {
  clubs: { label: "Клубы", description: "Клубы и студенческие сообщества" },
  courses: { label: "Курсы", description: "Курсы и учебные программы" },
  opportunities: { label: "Возможности", description: "Проекты, стажировки и другие способы включиться" },
  about: { label: "Об ITAM", description: "Как устроен ITAM и как с нами связаться" },
  help: { label: "Помощь", description: "Ответы на частые вопросы и полезные инструкции" }
};

function knowledgeSectionLabel(section: Pick<KnowledgeSection, "slug" | "title">): string {
  return knowledgeSectionMeta[section.slug]?.label || section.title;
}

function knowledgeSectionDescription(section: KnowledgeSection): string {
  return knowledgeSectionMeta[section.slug]?.description || section.description;
}

function KnowledgeCatalog({
  initialArticleId,
  onOpenMentors,
  onDetailChange
}: {
  initialArticleId?: number;
  onOpenMentors: () => void;
  onDetailChange: (open: boolean) => void;
}) {
  const [sections, setSections] = useState<KnowledgeSection[]>([]);
  const [allArticles, setAllArticles] = useState<KnowledgeArticleSummary[]>([]);
  const [section, setSection] = useState<string>();
  const [articleStack, setArticleStack] = useState<KnowledgeArticle[]>([]);
  const [courseSeries, setCourseSeries] = useState<Series[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [busySeriesId, setBusySeriesId] = useState<number>();
  const [clubMembers, setClubMembers] = useState<ClubPageMember[]>([]);
  const [clubMemberDetail, setClubMemberDetail] = useState<PublicMemberProfile>();
  const articleTrailRef = useRef<KnowledgeArticle[]>([]);
  const articleDepthRef = useRef(0);
  const articleRequestRef = useRef(0);
  const selected = articleStack.at(-1);

  const showArticle = useCallback((item: KnowledgeArticle) => {
    const nextTrail = [...articleTrailRef.current.slice(0, articleDepthRef.current), item];
    articleTrailRef.current = nextTrail;
    articleDepthRef.current = nextTrail.length;
    window.history.pushState(knowledgeHistoryState(nextTrail.length), "");
    setArticleStack(nextTrail);
  }, []);

  const closeArticle = useCallback(() => {
    articleRequestRef.current += 1;
    if (articleDepthRef.current <= 0) return;
    const nextDepth = articleDepthRef.current - 1;
    articleDepthRef.current = nextDepth;
    setArticleStack(articleTrailRef.current.slice(0, nextDepth));
    window.history.back();
  }, []);

  const openMentors = useCallback(() => {
    articleRequestRef.current += 1;
    const depth = articleDepthRef.current;
    articleDepthRef.current = 0;
    articleTrailRef.current = [];
    setArticleStack([]);
    if (depth > 0) window.history.go(-depth);
    onOpenMentors();
  }, [onOpenMentors]);

  const openArticle = async (articleId: number) => {
    const requestId = ++articleRequestRef.current;
    setError(undefined);
    try {
      const item = await api.article(articleId);
      if (articleRequestRef.current !== requestId) return;
      showArticle(item);
      void api.track("knowledge_opened", "knowledge_article", articleId);
      void api.recordOnboardingArticleView(articleId).catch(() => undefined);
    } catch (reason) {
      if (articleRequestRef.current === requestId) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть материал");
      }
    }
  };

  const openArticleBySlug = async (slug: string) => {
    const requestId = ++articleRequestRef.current;
    setError(undefined);
    try {
      const item = await api.articleBySlug(slug);
      if (articleRequestRef.current !== requestId) return;
      showArticle(item);
      void api.track("knowledge_opened", "knowledge_article", item.id);
      void api.recordOnboardingArticleView(item.id).catch(() => undefined);
    } catch (reason) {
      if (articleRequestRef.current === requestId) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть материал");
      }
    }
  };

  useEffect(() => {
    if (knowledgeHistoryDepth(window.history.state) !== articleDepthRef.current) {
      window.history.replaceState(knowledgeHistoryState(articleDepthRef.current), "");
    }
    const handlePopState = (event: PopStateEvent) => {
      const nextDepth = Math.min(knowledgeHistoryDepth(event.state), articleTrailRef.current.length);
      articleDepthRef.current = nextDepth;
      setArticleStack(articleTrailRef.current.slice(0, nextDepth));
    };
    window.addEventListener("popstate", handlePopState);
    return () => {
      articleRequestRef.current += 1;
      window.removeEventListener("popstate", handlePopState);
    };
  }, []);

  useEffect(() => {
    if (initialArticleId && articleDepthRef.current === 0) {
      void openArticle(initialArticleId);
    }
  }, [initialArticleId]);

  useEffect(() => {
    void Promise.all([api.sections(), api.series(), api.articles()])
      .then(([sectionItems, seriesItems, articleItems]) => {
        setSections(sectionItems);
        setCourseSeries(seriesItems.filter((item) => item.series_type === "course"));
        setAllArticles(articleItems);
        setLoading(false);
      })
      .catch((reason) => {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить возможности");
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    const previousBehavior = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    window.scrollTo(0, 0);
    root.style.scrollBehavior = previousBehavior;
  }, [selected?.id]);

  useEffect(() => {
    setClubMembers([]);
    setClubMemberDetail(undefined);
    if (selected?.entity_type !== "club" || !selected.entity_id) return;
    let active = true;
    void api.clubMembers(selected.entity_id)
      .then((items) => { if (active) setClubMembers(items); })
      .catch(() => undefined);
    return () => { active = false; };
  }, [selected?.entity_id, selected?.entity_type]);

  useEffect(() => {
    onDetailChange(Boolean(selected));
    return () => onDetailChange(false);
  }, [onDetailChange, selected]);

  useEffect(() => {
    if (!selected) return;
    const back = clubMemberDetail ? () => setClubMemberDetail(undefined) : closeArticle;
    return acquireTelegramBackButton(back);
  }, [closeArticle, clubMemberDetail, selected]);

  const toggleSubscription = async (article: KnowledgeArticle) => {
    const targetType = article.entity_type === "club" ? "club" : article.entity_type === "series" ? "series" : "article";
    const targetId = article.entity_type === "club" || article.entity_type === "series" ? article.entity_id : article.id;
    if (!targetId) return;
    try {
      await api.subscribe(targetType, targetId, !article.subscribed);
      if (!article.subscribed) {
        const eventName = targetType === "club" ? "club_followed" : targetType === "series" ? "course_followed" : "next_step_opened";
        void api.track(eventName, targetType, targetId, {
          article_id: article.id,
          club_id: targetType === "club" ? targetId : undefined,
          series_id: targetType === "series" ? targetId : undefined,
          properties: { target_type: targetType }
        });
      }
      const updated = { ...article, subscribed: !article.subscribed };
      const currentIndex = articleDepthRef.current - 1;
      if (currentIndex >= 0) articleTrailRef.current[currentIndex] = updated;
      setArticleStack((items) => items.map((item, index) =>
        index === items.length - 1 ? updated : item
      ));
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось изменить подписку");
    }
  };

  const toggleSeriesSubscription = async (course: Series) => {
    if (busySeriesId === course.id) return;
    setBusySeriesId(course.id);
    setError(undefined);
    try {
      await api.subscribe("series", course.id, !course.subscribed);
      if (!course.subscribed) {
        void api.track("course_followed", "series", course.id, {
          series_id: course.id,
          club_id: course.attribution.lead_club_id,
          properties: { target_type: "series" }
        });
      }
      setCourseSeries((items) => items.map((item) => item.id === course.id ? { ...item, subscribed: !item.subscribed } : item));
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось изменить подписку на курс");
      hapticNotification("error");
    } finally {
      setBusySeriesId((current) => current === course.id ? undefined : current);
    }
  };

  if (clubMemberDetail) {
    return <PublicMemberDetail member={clubMemberDetail} onBack={() => setClubMemberDetail(undefined)} />;
  }

  if (selected) {
    const selectedSection = sections.find((item) => item.slug === selected.section_slug);
    const sectionTitle = selectedSection ? knowledgeSectionLabel(selectedSection) : selected.section_slug;
    const normalizedSummary = selected.summary.trim().replace(/\s+/g, " ").toLocaleLowerCase("ru-RU");
    const normalizedBody = selected.body.trim().replace(/\s+/g, " ").toLocaleLowerCase("ru-RU");
    const showSummary = Boolean(normalizedSummary && normalizedBody && !normalizedBody.startsWith(normalizedSummary));
    return (
      <section className="page detail-page">
        <button className="back" onClick={closeArticle} type="button"><Icon name="arrow" />{articleStack.length > 1 ? "Назад" : "Все возможности"}</button>
        {selected.cover_image_url && <img className={`knowledge-cover${selected.article_type === "club" ? " knowledge-cover--logo" : ""}`} src={selected.cover_image_url} alt="" decoding="async" />}
        {!selected.cover_image_url && <div className="knowledge-detail__icon"><Icon name={knowledgeIcons[selected.article_type]} size={26} /></div>}
        <span className="eyebrow">{sectionTitle}</span>
        <h1>{selected.title}</h1>
        {showSummary && <p className="knowledge-lead">{selected.summary}</p>}
        <ChunkErrorBoundary key={selected.id} section="knowledge_markdown" title="Не удалось открыть материал">
          <Suspense fallback={<LoadingState label="Открываем материал…" />}>
            <MarkdownContent
              onOpenArticle={(slug) => void openArticleBySlug(slug)}
              tableOfContents={
                selected.slug === "baza-znaniy-hakaton-kluba"
              }
            >
              {selected.body || selected.summary}
            </MarkdownContent>
          </Suspense>
        </ChunkErrorBoundary>
        {clubMembers.length > 0 && <><SectionHeading title="Команда клуба" caption="Люди, к которым можно обратиться" /><div className="club-team-list">{clubMembers.map((member) => <button className="club-team-member" key={member.user_id} type="button" onClick={() => void api.member(member.user_id).then((profile) => { setClubMemberDetail(profile); window.scrollTo(0, 0); }).catch(() => setError("Не удалось открыть профиль участника"))}><MemberAvatar member={member} /><span><strong>{member.display_name}</strong><small>{member.title}{member.educational_group ? ` · ${member.educational_group}` : ""}</small></span><Icon name="chevron" size={16} /></button>)}</div></>}
        {selected.slug === "programma-mentorstva" && <button className="primary" onClick={openMentors} type="button"><Icon name="users" />Выбрать ментора</button>}
        {(selected.article_type === "club" || selected.article_type === "course") && <button className={`${selected.subscribed ? "secondary" : "primary"} knowledge-subscribe`} onClick={() => void toggleSubscription(selected)} type="button"><Icon name={selected.subscribed ? "check" : "bell"} />{selected.article_type === "course" ? (selected.subscribed ? "Вы записаны" : "Записаться на курс") : (selected.subscribed ? "Обновления включены" : "Подписаться на обновления")}</button>}
        <div className="link-list">{selected.links.map((link) => <a className="link-button" href={link.url} key={`${link.label}-${link.url}`} rel="noopener noreferrer" target="_blank"><span>{link.label}</span><Icon name="external" /></a>)}</div>
      </section>
    );
  }

  const activeSection = sections.find((item) => item.slug === section);
  const activeSectionLabel = activeSection ? knowledgeSectionLabel(activeSection) : undefined;
  const activeSectionDescription = activeSection ? knowledgeSectionDescription(activeSection) : undefined;
  const filterSections = sections.filter((item) => item.slug !== "about" && item.slug !== "help");
  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  const articles = allArticles.filter((article) =>
    (!section || article.section_slug === section)
    && (!normalizedQuery || `${article.title} ${article.summary}`.toLocaleLowerCase("ru-RU").includes(normalizedQuery))
  );
  const matchingCourses = filterOpportunitiesCourses(courseSeries, query, section);
  const courseCatalogVisible = matchingCourses.length > 0;

  return (
    <section className="page">
      <div className="page-title"><span className="eyebrow">Возможности ITAM</span><h1>Найдите своё в IT</h1><p>Клубы, курсы, проекты и люди, с которых можно начать</p></div>
      <label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск по возможностям</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Клуб, курс или справка" /></label>
      <div className="chips" role="group" aria-label="Разделы возможностей">
        <button aria-pressed={!section} className={!section ? "chip chip--active" : "chip"} onClick={() => { setSection(undefined); hapticSelection(); }} type="button">Все</button>
        {filterSections.map((item) => <button aria-pressed={section === item.slug} className={section === item.slug ? "chip chip--active" : "chip"} key={item.id} onClick={() => { setSection(item.slug); hapticSelection(); }} type="button">{knowledgeSectionLabel(item)}</button>)}
      </div>
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      {courseCatalogVisible && <><SectionHeading title="Регулярные курсы" caption="Запишитесь на курс — бот напомнит о занятиях и переносах" /><div className="horizontal-cards">{matchingCourses.map((course) => <article className="course-card" key={`series-${course.id}`}><span className="course-card__icon"><Icon name="book" /></span><StatusPill tone="accent">Регулярный курс</StatusPill><strong>{course.title}</strong><p>{course.summary || `${course.upcoming_occurrences} предстоящих занятий`}</p><button className="card-action" disabled={busySeriesId === course.id} type="button" onClick={() => void toggleSeriesSubscription(course)}><Icon name={course.subscribed ? "check" : "bell"} />{course.subscribed ? "Вы записаны" : "Записаться на курс"}</button></article>)}</div></>}
      {(!courseCatalogVisible || articles.length > 0) && <SectionHeading title={query ? "Результаты поиска" : activeSectionLabel || "Все возможности"} caption={query ? `По запросу «${query}»` : activeSectionDescription || "Клубы, курсы, проекты и полезные материалы"} />}
      {loading ? <LoadingState label="Ищем возможности…" /> : articles.length > 0 && <div className="knowledge-grid">{articles.map((article) => { const articleSection = sections.find((item) => item.slug === article.section_slug); return <button className={`knowledge-card${article.cover_image_url ? " knowledge-card--image" : ""}${article.cover_image_url && article.article_type === "club" ? " knowledge-card--logo" : ""}`} key={article.id} onClick={() => void openArticle(article.id)} type="button">{article.cover_image_url && <img className="knowledge-card__cover" src={article.cover_image_url} alt="" loading="lazy" decoding="async" />}<span className="knowledge-card__icon"><Icon name={knowledgeIcons[article.article_type]} /></span><span className="eyebrow">{articleSection ? knowledgeSectionLabel(articleSection) : article.section_slug}</span><strong>{article.title}</strong><span>{article.summary}</span><span className="knowledge-card__more">Подробнее <Icon name="chevron" size={16} /></span></button>; })}</div>}
      {!loading && articles.length === 0 && !courseCatalogVisible && (query
        ? <EmptyState icon="search" title="Ничего не нашли" text="Попробуйте другой запрос или измените фильтр" action={<button className="secondary secondary--fit" type="button" onClick={() => { setQuery(""); setSection(undefined); }}>Сбросить поиск</button>} />
        : activeSectionLabel
          ? <EmptyState icon="book" title={`В разделе «${activeSectionLabel}» пока пусто`} text="Материалы появятся здесь после публикации" action={<button className="secondary secondary--fit" type="button" onClick={() => setSection(undefined)}>Показать все возможности</button>} />
          : <EmptyState icon="compass" title="Витрина пока пуста" text="Клубы, курсы и проекты появятся здесь после публикации" />)}
    </section>
  );
}

export function KnowledgeTab({
  initialArticleId,
  onDetailChange
}: {
  initialArticleId?: number;
  onDetailChange: (open: boolean) => void;
}) {
  const [mode, setMode] = useState<"catalog" | "mentors" | "people">("catalog");
  const [detailOpen, setDetailOpen] = useState(false);
  useEffect(() => onDetailChange(detailOpen), [detailOpen, onDetailChange]);
  useEffect(() => () => onDetailChange(false), [onDetailChange]);
  return (
    <div className="knowledge-hub">
      {!detailOpen && (
        <div className="view-switch-sticky">
          <div className="view-switch view-switch--three" role="tablist" aria-label="Раздел возможностей">
            <button role="tab" aria-selected={mode === "catalog"} className={mode === "catalog" ? "view-switch__item view-switch__item--active" : "view-switch__item"} onClick={() => { setMode("catalog"); setDetailOpen(false); hapticSelection(); }} type="button"><Icon name="compass" />Витрина</button>
            <button role="tab" aria-selected={mode === "mentors"} className={mode === "mentors" ? "view-switch__item view-switch__item--active" : "view-switch__item"} onClick={() => { setMode("mentors"); setDetailOpen(false); hapticSelection(); }} type="button"><Icon name="users" />Менторы</button>
            <button role="tab" aria-selected={mode === "people"} className={mode === "people" ? "view-switch__item view-switch__item--active" : "view-switch__item"} onClick={() => { setMode("people"); setDetailOpen(false); hapticSelection(); }} type="button"><Icon name="search" />Люди</button>
          </div>
        </div>
      )}
      {mode === "catalog"
        ? <KnowledgeCatalog initialArticleId={initialArticleId} onOpenMentors={() => { setMode("mentors"); setDetailOpen(false); }} onDetailChange={setDetailOpen} />
        : mode === "mentors"
          ? <MentorsView onDetailChange={setDetailOpen} />
          : <PeopleView onDetailChange={setDetailOpen} />}
    </div>
  );
}
