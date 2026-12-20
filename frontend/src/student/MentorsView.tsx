import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { api } from "../api";
import { acquireTelegramBackButton, hapticNotification } from "../telegram";
import type { Mentor, MentorSummary, MentorshipRequest } from "../types";
import { EmptyState, Icon, LoadingState, SectionHeading, StatusPill } from "../ui";
import { MentorAvatar, pluralize } from "./shared";

type MentorshipQuestion = {
  id: string;
  kind: "area" | "text" | "single" | "multi";
  label: string;
  hint?: string;
  placeholder?: string;
  options?: readonly string[];
  other?: boolean;
  otherInput?: boolean;
  condition?: { choice: string; placeholder: string };
  example?: string;
};

const mentorshipGoals: { id: string; label: string; questions: MentorshipQuestion[] }[] = [
  { id: "choice", label: "Выбор между вариантами", questions: [
    { id: "c1", kind: "area", label: "Между чем выбираешь?", placeholder: "Опиши варианты, между которыми колеблешься", example: "c1" },
    { id: "c2", kind: "area", label: "Что уже знаешь про каждый вариант?", placeholder: "Что читал, с кем говорил, что пробовал", example: "c2" },
    { id: "c3", kind: "multi", label: "Что мешает решить самому?", hint: "Можно несколько", options: ["Мало понимаю рынок", "Не знаю, моё ли это", "Слишком много информации", "Другое"], other: true }
  ] },
  { id: "plan", label: "План на ближайшие месяцы", questions: [
    { id: "p1", kind: "area", label: "К чему план?", hint: "Роль или направление и срок", placeholder: "Куда хочешь прийти и к какому сроку", example: "p1" },
    { id: "p3", kind: "area", label: "Что уже сделано к этой цели?", placeholder: "Где ты сейчас на пути к цели", example: "p3" },
    { id: "p2", kind: "single", label: "Сколько времени в неделю готов вкладывать?", options: ["До 3 часов", "3–6 часов", "6–10 часов", "Больше 10 часов"] }
  ] },
  { id: "review", label: "Разбор моего плана", questions: [
    { id: "r1", kind: "area", label: "Вставь план или ссылку на него", placeholder: "Текст плана или ссылка на Notion, Google Docs" },
    { id: "r2", kind: "area", label: "В чём сомневаешься или что смущает?", placeholder: "Что в плане вызывает вопросы", example: "r2" }
  ] },
  { id: "topic", label: "Разобраться в теме", questions: [
    { id: "t1", kind: "area", label: "В чём хочешь разобраться?", placeholder: "Тема, технология или область", example: "t1" },
    { id: "t2", kind: "area", label: "Что уже понятно, а что нет?", placeholder: "Где начинается путаница", example: "t2" }
  ] },
  { id: "qs", label: "Ответы на конкретные вопросы", questions: [
    { id: "q1", kind: "area", label: "Твои вопросы", hint: "Списком, каждый с новой строки", placeholder: "1. …\n2. …", example: "q1" },
    { id: "q2", kind: "multi", label: "Зачем тебе ответы?", hint: "Можно несколько", options: ["Стажировка или работа", "Выбор направления", "Свой проект", "Учёба"], otherInput: true }
  ] },
  { id: "mock", label: "Мок-собеседование", questions: [
    { id: "m1", kind: "text", label: "На какую позицию готовишься?", hint: "Роль и уровень", placeholder: "Роль и уровень", example: "m1" },
    { id: "m2", kind: "single", label: "Есть ли реальное собеседование впереди?", options: ["Да, уже назначено", "Откликаюсь, жду приглашений", "Нет, тренируюсь заранее"], condition: { choice: "Да, уже назначено", placeholder: "Компания и дата" } },
    { id: "m3", kind: "multi", label: "Какой этап хочешь прогнать?", hint: "Можно несколько", options: ["Алгоритмы / live-coding", "Техническое по стеку", "System design", "Кейс (для продакта или аналитика)", "Поведенческое / HR", "Не знаю, как оно устроено"] },
    { id: "m4", kind: "text", label: "Резюме или ссылка на него", hint: "Ментору проще собрать вопросы под тебя", placeholder: "Ссылка на резюме" }
  ] },
  { id: "own", label: "Напишу свой вариант", questions: [
    { id: "o1", kind: "area", label: "Что должно получиться?", placeholder: "Опиши результат, после которого запрос можно считать закрытым", example: "o1" }
  ] },
  { id: "unsure", label: "Пока не знаю", questions: [
    { id: "u1", kind: "area", label: "Что сейчас непонятно или беспокоит?", placeholder: "Что крутится в голове, когда думаешь про учёбу и работу", example: "u1" },
    { id: "u2", kind: "area", label: "Куда хочешь в идеале?", placeholder: "Кем видишь себя через год-два", example: "u2" }
  ] }
];

const mentorshipCourses = ["1 курс", "2 курс", "3 курс", "4 курс", "Магистратура", "Выпускник"];
const mentorshipFormats = ["Встреча вживую", "Созвон", "Переписка или голосовые", "Не важно"];
const mentorshipExperienceTopics = ["Учёба", "Самообучение и курсы", "Олимпиады", "Хакатоны", "Свои проекты", "Работа или стажировка", "Опыт вне IT"];

type MentorshipExamplePool = { pat?: readonly string[]; s?: readonly string[]; m?: readonly string[]; l?: readonly string[] };

const mentorshipExamplePools: Record<string, MentorshipExamplePool> = {
  exp: {
    pat: ["m", "l"],
    m: ["Python на уровне ЕГЭ, программировал Arduino, на фрилансе делал дизайн карточек для маркетплейсов", "Два года олимпиадного программирования на C++, дошёл до регионального этапа", "Прошёл половину курса по аналитике в Яндекс Практикуме, SQL пишу уверенно", "Кроме школьной информатики пока ничего, зато год работал бариста и вёл смены"],
    l: ["Python уверенно: писал парсеры и Telegram-бота, им пользуются 30 человек. Git знаю на базовом уровне, с базами данных почти не работал", "На хакатоне ITAM делал бэкенд на FastAPI и базу на PostgreSQL, фронт делали другие. До вуза два года спортпрога", "Полгода работаю в поддержке в IT-компании: разбираю логи и пишу SQL-запросы. Хочу перейти в разработку, сам учу Java", "В IT только школьная информатика, но три года вела паблик про кино: 5 тысяч подписчиков, сама делала дизайн и аналитику"]
  },
  c1: {
    s: ["Бэкенд или продакт", "Go или Java", "ML или аналитика", "Учёба или работа"],
    m: ["Go, Java или остаться на Python", "Идти на стажировку сейчас или после второго курса", "Бросать ли подработку ради учёбы"],
    l: ["Позвали на стажировку в банк, а я хотел в продуктовую компанию. Идти сейчас или ждать весеннего отбора?", "Нравится и дизайн, и фронтенд. Не понимаю, во что вкладываться, чтобы через год найти работу"]
  },
  c2: {
    s: ["Почти ничего", "Читал Хабр", "Смотрел пару видео", "Спрашивал друзей"],
    m: ["Друг работает бэкендером, рассказывал про задачи", "Прошёл вводные курсы по обоим"],
    l: ["Про аналитику смотрел видео и пробовал SQL, про ML знаю только то, что там много математики"]
  },
  p1: {
    s: ["Стажировка летом", "Первый оффер", "Поступить в ШАД", "Джун к выпуску"],
    m: ["Стажировка в Яндексе летом", "2–3 проекта в портфолио к весне", "Первая подработка до зимы"],
    l: ["К концу семестра понять, моё ли вообще анализ данных, и если да, сделать первый проект", "Срок не знаю, но хочу за этот год начать зарабатывать на коде хотя бы немного"]
  },
  t1: {
    s: ["Бэкенд целиком", "Как устроен деплой", "Базы данных", "Что такое микросервисы"],
    m: ["Как связаны фронт, бэк и база данных", "Чем Docker отличается от Kubernetes"],
    l: ["Прошёл школу разработки, но в голове каша из терминов: хочу понять, как всё связано в реальном проекте"]
  },
  t2: {
    s: ["Синтаксис понятен", "Путаюсь в терминах", "Не понимаю сети"],
    m: ["Код писать умею, архитектуру не понимаю", "По отдельности понятно, вместе нет"],
    l: ["Сервис на Flask написал сам, а что происходит, когда он попадает на сервер, уже не понимаю"]
  },
  p3: {
    s: ["Пока ничего", "Решаю LeetCode", "Составил резюме"],
    m: ["Прошёл два собеса, жду финал", "Откликнулся в пять компаний"],
    l: ["Сделал учебный проект на Django и решил сотню задач на LeetCode, но на отклики пока тишина"]
  },
  r2: {
    s: ["Слишком много тем", "Не успеваю", "Порядок тем"],
    m: ["Не уверен, что успею к лету", "Нужны ли алгоритмы для бэкенда?"],
    l: ["План собран из роадмапа на GitHub, но непонятно, что реально спрашивают на стажировках, а что можно пропустить"]
  },
  q1: {
    s: ["Нужен ли английский?", "Что учить первым?", "Сколько платят стажёрам?"],
    m: ["Как выглядит тестовое в Т-Банк?", "Считаются ли пет-проекты опытом?"],
    l: ["Как совмещать работу с учёбой на втором курсе и не вылететь? Реально ли это с нашим расписанием?"]
  },
  m1: {
    s: ["Стажёр-аналитик", "Джун на Go", "Стажёр QA", "Стажёр-продакт"],
    m: ["Стажёр-аналитик в Т-Банк", "Джун iOS, первое собеседование в жизни", "Отбор в летнюю школу после тестового"],
    l: ["Пока хочу понять, как вообще проходят собесы, чтобы весной не растеряться на первом настоящем"]
  },
  o1: {
    s: ["Понять, куда расти", "Разбор резюме", "Совет по проекту"],
    m: ["Разобрать резюме перед откликами", "Понять, стоит ли идти в олимпиадное"],
    l: ["Чтобы кто-то посмотрел мой пет-проект и сказал, что в нём не так с точки зрения продакшена"]
  },
  u2: {
    s: ["Пока не знаю", "В геймдев", "В аналитику"],
    m: ["Делать то, чем пользуются люди", "Кем-то вроде аналитика, но это неточно"],
    l: ["Хочу работу, где видно результат: написал, и через неделю этим пользуются. Направление пока не важно"]
  },
  u1: {
    s: ["Не понимаю, куда расти", "Боюсь не найти работу", "Нет прогресса"],
    m: ["Не понимаю, заменит ли ИИ джунов", "Все уже на стажировках, а я нет", "Учусь, но не вижу, зачем"],
    l: ["Слышу, что ИИ скоро будет писать код сам, и не понимаю, есть ли смысл дальше учиться программированию"]
  }
};

function buildMentorshipExampleFrames(pool: MentorshipExamplePool): string[][] {
  const pattern = pool.pat ?? ["sss", "sm", "l"];
  const index = { s: 0, m: 0, l: 0 };
  const count = Math.max(3, pool.s?.length ?? 0, (pool.m?.length ?? 0) * pattern.length, (pool.l?.length ?? 0) * pattern.length);
  return Array.from({ length: count }, (_, frame) => [...pattern[frame % pattern.length]].map((size) => {
    const key = size as "s" | "m" | "l";
    const examples = pool[key] ?? [];
    const value = examples[index[key] % examples.length];
    index[key] += 1;
    return value;
  }).filter((value): value is string => Boolean(value)));
}

function MentorshipExamples({ poolKey }: { poolKey: string }) {
  const pool = mentorshipExamplePools[poolKey];
  const frames = useMemo(() => pool ? buildMentorshipExampleFrames(pool) : [], [pool]);
  const [active, setActive] = useState(0);
  const [reducedMotion, setReducedMotion] = useState(false);
  const stageRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const stage = stageRef.current;
    if (!stage) return;
    const elements = Array.from(stage.children) as HTMLElement[];
    const measure = () => {
      const height = Math.max(0, ...elements.map((element) => element.scrollHeight));
      if (height) stage.style.height = `${height}px`;
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? undefined : new ResizeObserver(measure);
    elements.forEach((element) => observer?.observe(element));
    window.addEventListener("resize", measure);
    let mounted = true;
    void document.fonts?.ready.then(() => { if (mounted) measure(); });
    return () => {
      mounted = false;
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [frames]);

  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReducedMotion(preference.matches);
    update();
    if (preference.addEventListener) {
      preference.addEventListener("change", update);
      return () => preference.removeEventListener("change", update);
    }
    preference.addListener(update);
    return () => preference.removeListener(update);
  }, []);

  useEffect(() => {
    if (reducedMotion || frames.length < 2) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") setActive((current) => (current + 1) % frames.length);
    }, 4200);
    return () => window.clearInterval(timer);
  }, [frames.length, reducedMotion]);

  if (!frames.length) return null;
  return (
    <div className="mentorship-examples" aria-label="Примеры ответов">
      <span className="mentorship-examples__label">Например:</span>
      <div className="mentorship-examples__stage" ref={stageRef}>
        {frames.map((frame, index) => (
          <div className={index === active ? "mentorship-examples__frame mentorship-examples__frame--active" : "mentorship-examples__frame"} aria-hidden={index !== active} key={index}>
            {frame.map((example, item) => <span className="mentorship-examples__item" key={`${item}-${example}`}>{example}</span>)}
          </div>
        ))}
      </div>
    </div>
  );
}

function MentorshipRequestForm({
  mentor,
  existing,
  visitId,
  onCreated,
  onWithdrawn
}: {
  mentor?: Mentor;
  existing?: MentorshipRequest;
  visitId: string;
  onCreated: (item: MentorshipRequest) => void;
  onWithdrawn: (requestId: number) => void;
}) {
  const [course, setCourse] = useState("");
  const [experience, setExperience] = useState("");
  const [goalId, setGoalId] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [selections, setSelections] = useState<Record<string, string[]>>({});
  const [extra, setExtra] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const trackedFields = useRef(new Set<string>());
  const openedTargets = useRef(new Set<string>());
  const formRef = useRef<HTMLFormElement>(null);
  const selectedGoal = mentorshipGoals.find((item) => item.id === goalId);

  const changeAnswer = (id: string, value: string) => setAnswers((current) => ({ ...current, [id]: value }));
  const changeSelection = (id: string, value: string, multiple: boolean) => setSelections((current) => {
    const previous = current[id] ?? [];
    return { ...current, [id]: multiple ? previous.includes(value) ? previous.filter((item) => item !== value) : [...previous, value] : [value] };
  });
  const questionAnswer = (question: MentorshipQuestion) => {
    if (question.kind === "area" || question.kind === "text") return (answers[question.id] ?? "").trim();
    const selected = (selections[question.id] ?? []).map((choice) => {
      if (question.other && choice === "Другое") return (answers[`${question.id}-other`] ?? "").trim() || choice;
      if (question.condition?.choice === choice) {
        const detail = (answers[`${question.id}-condition`] ?? "").trim();
        return detail ? `${choice}: ${detail}` : choice;
      }
      return choice;
    });
    if (question.otherInput && (answers[`${question.id}-free`] ?? "").trim()) selected.push(answers[`${question.id}-free`].trim());
    return selected.join(", ");
  };

  const activeStatuses = ["submitted", "matching", "contacted", "accepted"];
  const active = existing ? activeStatuses.includes(existing.status) : false;
  const recent = existing ? Date.now() - Date.parse(existing.created_at) < 7 * 24 * 60 * 60 * 1000 : false;
  const sameTarget = existing
    ? mentor
      ? existing.mentor_id === mentor.id
      : existing.mentor_id === null
    : false;
  const formAvailable = !(existing && (active || (existing.status !== "withdrawn" && recent)));
  const targetKey = mentor?.slug || "matching";
  const analyticsProperties = { visit_id: visitId, matching: !mentor, ...(mentor ? { mentor_slug: mentor.slug } : {}) };
  const trackFormOpened = () => {
    if (!formAvailable || openedTargets.current.has(targetKey)) return;
    openedTargets.current.add(targetKey);
    void api.track("mentorship_form_opened", "mentor", mentor?.id, { properties: analyticsProperties });
  };
  useEffect(() => {
    const element = formRef.current;
    if (!formAvailable || !element) return;
    if (!("IntersectionObserver" in window)) { trackFormOpened(); return; }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        trackFormOpened();
        observer.disconnect();
      }
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [formAvailable, targetKey, visitId, mentor?.id]);
  const trackFormElement = (target: EventTarget | null) => {
    if (!(target instanceof Element)) return;
    const field = target.closest("[data-analytics-field]")?.getAttribute("data-analytics-field");
    if (!field || trackedFields.current.has(field)) return;
    trackFormOpened();
    trackedFields.current.add(field);
    void api.track("mentorship_form_interacted", "mentor", mentor?.id, {
      properties: { ...analyticsProperties, form_element: field }
    });
  };
  const withdrawExisting = async () => {
    if (!existing) return;
    setBusy(true);
    setMessage(undefined);
    try {
      await api.withdrawMentorshipRequest(existing.id);
      onWithdrawn(existing.id);
      hapticNotification("success");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось отозвать заявку");
    } finally {
      setBusy(false);
    }
  };
  if (existing && active && sameTarget) {
    return <div className="mentorship-status-card"><span className="mentorship-status-card__icon"><Icon name="check" /></span><div><strong>Заявка отправлена</strong><p>Координатор программы получил запрос и свяжется с тобой в Telegram. Статус заявки также отображается в профиле.</p></div></div>;
  }
  if (existing && (active || (existing.status !== "withdrawn" && recent))) {
    const availableAt = new Date(Date.parse(existing.created_at) + 7 * 24 * 60 * 60 * 1000);
    const availableLabel = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }).format(availableAt);
    return <div className="mentorship-status-card"><span className="mentorship-status-card__icon"><Icon name="clock" /></span><div><strong>{active ? "Сначала завершите текущий запрос" : `Новая заявка — после ${availableLabel}`}</strong><p>{active ? "Лучше сосредоточиться на одном диалоге: так проще применить обратную связь и понять, что действительно помогает. Если хочешь выбрать другого ментора, отзови текущую заявку." : "Небольшая пауза поможет спокойно осмыслить рекомендации и точнее сформулировать следующий запрос."}</p>{existing.mentor_name && <small>Текущая заявка: {existing.mentor_name}</small>}{active && <button className="secondary secondary--fit" disabled={busy} onClick={() => void withdrawExisting()} type="button">{busy ? "Отзываем…" : "Отозвать текущую заявку"}</button>}{message && <p className="form-message error-text" role="alert">{message}</p>}</div></div>;
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!experience.trim() || !selectedGoal) return;
    const goal = [
      `Результат после работы с ментором: ${selectedGoal.label}`,
      ...selectedGoal.questions.map((question) => {
        const answer = questionAnswer(question);
        return answer ? `${question.label}\n${answer}` : "";
      }).filter(Boolean)
    ].join("\n\n");
    const context = [
      course ? `Курс: ${course}` : "",
      `Опыт:\n${experience.trim()}`,
      extra.trim() ? `Что-то ещё:\n${extra.trim()}` : ""
    ].filter(Boolean).join("\n\n");
    const preferredFormat = (selections.format ?? []).join(", ");
    // Notifications show at most 1500 characters from each text field.
    if (goal.length > 1500 || context.length > 1500 || preferredFormat.length > 256) {
      setMessage("Сократи ответы: текст запроса и блок с опытом должны быть не длиннее 1500 символов каждый.");
      return;
    }
    setBusy(true);
    setMessage(undefined);
    try {
      const created = await api.submitMentorshipRequest({ mentor_id: mentor?.id ?? null, goal, context, preferred_format: preferredFormat, visit_id: visitId });
      onCreated(created);
      setMessage("Заявка отправлена. Статус появится в профиле.");
      hapticNotification("success");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось отправить заявку");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form ref={formRef} className="mentorship-form" onSubmit={(event) => void submit(event)}
      onFocusCapture={(event) => { if (event.target.matches("input, textarea, select")) trackFormElement(event.target); }}
      onClickCapture={(event) => { if (event.target instanceof Element && event.target.closest("button[data-analytics-field]")) trackFormElement(event.target); }}>
      <div className="mentorship-explainer"><Icon name="clock" /><span><strong>Это заявка, а не автоматическая бронь</strong><small>Она появится у координатора программы. Координатор согласует запрос с ментором и свяжется с тобой в Telegram; статус будет виден в профиле.</small></span></div>
      <div className="eyebrow">О тебе</div>
      <div role="group" aria-label="Курс"><strong className="mentorship-question-title">Курс</strong><div className="chips mentorship-choice-list">{mentorshipCourses.map((item) => <button key={item} type="button" data-analytics-field="course" aria-pressed={course === item} className={course === item ? "chip chip--active" : "chip"} onClick={() => setCourse(item)}>{item}</button>)}</div></div>
      <div>
        <label htmlFor="mentorship-experience">Твой опыт *<small className="inline-hint">По нему ментор поймёт твой уровень и не начнёт с азов или, наоборот, со сложного. Расскажи обо всём, что было, даже если это не IT</small></label>
        <div className="inline-hint">Можно рассказать про:</div>
        <div className="chips mentorship-choice-list">{mentorshipExperienceTopics.map((topic) => <button key={topic} type="button" data-analytics-field="experience" aria-pressed={experience.includes(`${topic}:`)} className={experience.includes(`${topic}:`) ? "chip chip--active" : "chip"} onClick={() => setExperience((current) => current.includes(`${topic}:`) ? current : `${current.trimEnd()}${current.trim() ? "\n" : ""}${topic}: `)}>{`+ ${topic}`}</button>)}</div>
        <textarea id="mentorship-experience" className="mentorship-experience-input" data-analytics-field="experience" required value={experience} onChange={(event) => setExperience(event.target.value)} placeholder="Что умеешь и что делал сам" />
        <MentorshipExamples poolKey="exp" />
      </div>
      <div className="eyebrow">Запрос</div>
      <div role="group" aria-label="Какой результат ты хочешь получить после работы с ментором?"><strong className="mentorship-question-title">Какой результат ты хочешь получить после работы с ментором? *</strong><div className="inline-hint">Выбери главное</div><div className="chips mentorship-choice-list">{mentorshipGoals.map((item) => <button key={item.id} type="button" data-analytics-field="goal" aria-pressed={goalId === item.id} className={goalId === item.id ? "chip chip--active" : "chip"} onClick={() => { if (goalId === item.id) return; setGoalId(item.id); setAnswers({}); setSelections((current) => ({ format: current.format ?? [] })); }}>{item.label}</button>)}</div></div>
      {selectedGoal?.questions.map((question) => (
        <div key={question.id} role={question.options ? "group" : undefined} aria-label={question.options ? question.label : undefined}>
          {question.options ? <>
            <strong className="mentorship-question-title">{question.label}</strong>
            {question.hint && <div className="inline-hint">{question.hint}</div>}
            <div className="chips mentorship-choice-list">{question.options.map((option) => <button key={option} type="button" data-analytics-field={question.id} aria-pressed={(selections[question.id] ?? []).includes(option)} className={(selections[question.id] ?? []).includes(option) ? "chip chip--active" : "chip"} onClick={() => changeSelection(question.id, option, question.kind === "multi")}>{option}</button>)}</div>
            {question.other && (selections[question.id] ?? []).includes("Другое") && <label className="mentorship-followup">Что именно?<input data-analytics-field={`${question.id}-other`} value={answers[`${question.id}-other`] ?? ""} onChange={(event) => changeAnswer(`${question.id}-other`, event.target.value)} placeholder="Что именно?" /></label>}
            {question.condition && (selections[question.id] ?? []).includes(question.condition.choice) && <label className="mentorship-followup">Компания и дата<input data-analytics-field={`${question.id}-condition`} value={answers[`${question.id}-condition`] ?? ""} onChange={(event) => changeAnswer(`${question.id}-condition`, event.target.value)} placeholder={question.condition.placeholder} /></label>}
            {question.otherInput && <label className="mentorship-followup">Другое<input data-analytics-field={`${question.id}-free`} value={answers[`${question.id}-free`] ?? ""} onChange={(event) => changeAnswer(`${question.id}-free`, event.target.value)} placeholder="Другое: напиши своё" /></label>}
          </> : <>
            <label>{question.label}{question.hint && <small className="inline-hint">{question.hint}</small>}{question.kind === "area" ? <textarea data-analytics-field={question.id} value={answers[question.id] ?? ""} onChange={(event) => changeAnswer(question.id, event.target.value)} placeholder={question.placeholder} /> : <input data-analytics-field={question.id} value={answers[question.id] ?? ""} onChange={(event) => changeAnswer(question.id, event.target.value)} placeholder={question.placeholder} />}</label>
            {question.example && <MentorshipExamples poolKey={question.example} />}
          </>}
        </div>
      ))}
      {selectedGoal && <div role="group" aria-label="Как удобнее общаться?"><strong className="mentorship-question-title">Как удобнее общаться?</strong><div className="inline-hint">Можно несколько</div><div className="chips mentorship-choice-list">{mentorshipFormats.map((item) => <button key={item} type="button" data-analytics-field="format" aria-pressed={(selections.format ?? []).includes(item)} className={(selections.format ?? []).includes(item) ? "chip chip--active" : "chip"} onClick={() => changeSelection("format", item, true)}>{item}</button>)}</div></div>}
      <label>Что-то ещё?<small className="inline-hint">О чём важно знать ментору</small><textarea data-analytics-field="extra" value={extra} onChange={(event) => setExtra(event.target.value)} /></label>
      <button className="primary" disabled={busy || !experience.trim() || !selectedGoal} type="submit"><Icon name="send" />{busy ? "Отправляем…" : mentor ? "Отправить запрос" : "Отправить заявку на подбор"}</button>
      {message && <p className="form-message" role="status">{message}</p>}
    </form>
  );
}

export function MentorsView({ onDetailChange }: { onDetailChange: (open: boolean) => void }) {
  const visitId = useRef(`m${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`).current;
  const sectionTracked = useRef(false);
  const [mentors, setMentors] = useState<MentorSummary[]>([]);
  const [requests, setRequests] = useState<MentorshipRequest[]>([]);
  const [selected, setSelected] = useState<Mentor>();
  const [query, setQuery] = useState("");
  const [specialty, setSpecialty] = useState<string>();
  const [showMatching, setShowMatching] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [openingMentorId, setOpeningMentorId] = useState<number>();
  const mentorRequestRef = useRef(0);

  useEffect(() => () => { mentorRequestRef.current += 1; }, []);

  useEffect(() => {
    if (sectionTracked.current) return;
    sectionTracked.current = true;
    void api.track("mentorship_section_opened", "mentorship", undefined, { properties: { visit_id: visitId } });
  }, [visitId]);

  useEffect(() => {
    void api.mentors()
      .then(setMentors)
      .catch((reason) => setError(reason instanceof Error ? reason.message : "Не удалось загрузить менторов"))
      .finally(() => setLoading(false));
    void api.mentorshipRequests()
      .then(setRequests)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!selected && !showMatching) return;
    return acquireTelegramBackButton(() => { setSelected(undefined); setShowMatching(false); });
  }, [selected, showMatching]);

  useEffect(() => {
    if (!selected && !showMatching) return;
    const root = document.documentElement;
    const previousBehavior = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    window.scrollTo(0, 0);
    root.style.scrollBehavior = previousBehavior;
  }, [selected?.id, showMatching]);

  useEffect(() => {
    onDetailChange(Boolean(selected || showMatching));
    return () => onDetailChange(false);
  }, [onDetailChange, selected, showMatching]);

  const blockingRequest = () => requests.find((item) => ["submitted", "matching", "contacted", "accepted"].includes(item.status)) || requests.find((item) => item.status !== "withdrawn" && Date.now() - Date.parse(item.created_at) < 7 * 24 * 60 * 60 * 1000);
  const registerRequest = (item: MentorshipRequest) => setRequests((items) => [item, ...items.filter((current) => current.id !== item.id)]);
  const registerWithdrawal = (requestId: number) => setRequests((items) => items.map((item) => item.id === requestId ? { ...item, status: "withdrawn" } : item));
  const openMentor = async (mentor: MentorSummary, index: number) => {
    const requestId = ++mentorRequestRef.current;
    setOpeningMentorId(mentor.id);
    setError(undefined);
    try {
      const item = await api.mentor(mentor.id);
      if (mentorRequestRef.current !== requestId) return;
      setSelected(item);
      void api.track("mentor_opened", "mentor", mentor.id, {
        properties: { visit_id: visitId, mentor_slug: mentor.slug, card_position: index + 1 }
      });
    } catch (reason) {
      if (mentorRequestRef.current === requestId) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть карточку ментора");
      }
    } finally {
      if (mentorRequestRef.current === requestId) setOpeningMentorId(undefined);
    }
  };

  if (selected) {
    return (
      <section className="page detail-page mentor-detail">
        <button className="back" onClick={() => setSelected(undefined)} type="button"><Icon name="arrow" />Все менторы</button>
        <MentorAvatar mentor={selected} large />
        <span className="eyebrow">ITAM Alumni · Ментор</span>
        <h1>{selected.display_name}</h1>
        <div className="tag-list">{selected.specialties.map((item) => <span key={item}>{item}</span>)}</div>
        <StatusPill tone={selected.availability_status === "closed" ? "neutral" : "success"}>{selected.availability_status === "open" ? "Принимает заявки" : selected.availability_status === "limited" ? "Количество мест ограничено" : "Новые заявки закрыты"}</StatusPill>
        {selected.bio && <><SectionHeading title="О менторе" /><p className="body-copy preline">{selected.bio}</p></>}
        {selected.work_experience && <><SectionHeading title="Опыт" /><p className="body-copy preline">{selected.work_experience}</p></>}
        {selected.help_topics && <><SectionHeading title="С чем поможет" /><p className="body-copy preline">{selected.help_topics}</p></>}
        {selected.audiences && <p className="mentor-audience"><Icon name="users" /><span><strong>Для кого</strong>{selected.audiences}</span></p>}
        {selected.formats.length > 0 && <div className="tag-list">{selected.formats.map((item) => <span key={item}>{item}</span>)}</div>}
        {selected.availability_status !== "closed" && <><SectionHeading title="Сформулируйте запрос" caption="Заявку сначала получит координатор программы" /><MentorshipRequestForm mentor={selected} existing={blockingRequest()} visitId={visitId} onCreated={registerRequest} onWithdrawn={registerWithdrawal} /></>}
        <div className="link-list">{selected.links.map((link) => <a className="link-button" href={link.url} key={link.url} rel="noopener noreferrer" target="_blank"><span>{link.label}</span><Icon name="external" /></a>)}{selected.source_url && <a className="secondary-source-link" href={selected.source_url} rel="noopener noreferrer" target="_blank">Архивная страница на info.itatmisis.ru <Icon name="external" size={14} /></a>}</div>
      </section>
    );
  }

  if (showMatching) {
    return (
      <section className="page detail-page">
        <button className="back" onClick={() => setShowMatching(false)} type="button"><Icon name="arrow" />Каталог менторов</button>
        <span className="eyebrow">Подбор с координатором</span>
        <h1>Поможем выбрать ментора</h1>
        <p className="body-copy">Опишите задачу, а команда программы предложит подходящего специалиста</p>
        <MentorshipRequestForm existing={blockingRequest()} visitId={visitId} onCreated={registerRequest} onWithdrawn={registerWithdrawal} />
      </section>
    );
  }

  const specialties = Array.from(new Set(mentors.flatMap((item) => item.specialties))).sort((left, right) => left.localeCompare(right, "ru")).slice(0, 16);
  const normalizedQuery = query.trim().toLocaleLowerCase("ru");
  const visible = mentors.filter((item) => (!specialty || item.specialties.includes(specialty)) && (!normalizedQuery || `${item.display_name} ${item.headline} ${item.specialties.join(" ")}`.toLocaleLowerCase("ru").includes(normalizedQuery)));

  return (
    <section className="page">
      <div className="page-title"><span className="eyebrow">ITAM Alumni</span><h1>Найдите своего ментора</h1><p>Выпускники помогают с карьерой, технологиями и выбором профессионального трека</p></div>
      <button className="matching-card" type="button" onClick={() => setShowMatching(true)}><span><small>Не знаете, кого выбрать?</small><strong>Опишите запрос — мы подберём</strong></span><Icon name="chevron" /></button>
      <label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск ментора</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Имя или направление" /></label>
      <div className="chips" role="group" aria-label="Специализации менторов"><button aria-pressed={!specialty} className={!specialty ? "chip chip--active" : "chip"} onClick={() => setSpecialty(undefined)} type="button">Все</button>{specialties.map((item) => <button aria-pressed={specialty === item} className={specialty === item ? "chip chip--active" : "chip"} onClick={() => setSpecialty(item)} type="button" key={item}>{item}</button>)}</div>
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      <SectionHeading title="Менторы" caption={`${visible.length} ${pluralize(visible.length, "специалист", "специалиста", "специалистов")}`} />
      {loading ? <LoadingState label="Загружаем менторов…" /> : <div className="mentor-grid">{visible.map((mentor, index) => <button className="mentor-card" disabled={openingMentorId === mentor.id} type="button" key={mentor.id} onClick={() => void openMentor(mentor, index)}><MentorAvatar mentor={mentor} /><span className="mentor-card__identity"><strong>{mentor.display_name}</strong><small>{mentor.headline}</small><span className="tag-list mentor-card__tags">{mentor.specialties.slice(0, 4).map((item) => <span key={item}>{item}</span>)}</span></span><span className={`availability-dot availability-dot--${mentor.availability_status}`} aria-label={mentor.availability_status === "closed" ? "Заявки закрыты" : "Принимает заявки"} /><span className="mentor-card__more">Подробнее <Icon name="chevron" size={16} /></span></button>)}</div>}
      {!loading && !visible.length && <EmptyState icon="search" title="Ментор не найден" text="Попробуйте другое направление или оставьте заявку на подбор" />}
    </section>
  );
}
