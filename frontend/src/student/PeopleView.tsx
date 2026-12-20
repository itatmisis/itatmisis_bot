import { useEffect, useState } from "react";

import { api } from "../api";
import { acquireTelegramBackButton, hapticSelection } from "../telegram";
import type { CollaborationFacet, CollaborationFacets, PublicMemberProfile, PublicMemberSummary } from "../types";
import { EmptyState, Icon, LoadingState, SectionHeading } from "../ui";
import { MemberAvatar, pluralize } from "./shared";

const CUSTOM_COLLABORATION_PREFIX = "custom:";

function collaborationValueLabel(value: string, options: CollaborationFacet[]): string {
  const option = options.find((item) => item.key === value);
  if (option) return option.label;
  return value.toLocaleLowerCase("ru-RU").startsWith(CUSTOM_COLLABORATION_PREFIX)
    ? value.slice(CUSTOM_COLLABORATION_PREFIX.length)
    : value;
}

export function CollaborationPicker({
  legend,
  description,
  customPlaceholder,
  options,
  value,
  onChange
}: {
  legend: string;
  description: string;
  customPlaceholder: string;
  options: CollaborationFacet[];
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const [customValue, setCustomValue] = useState("");
  const [customError, setCustomError] = useState<string>();
  const customInputId = legend === "Ищу в ITAM" ? "looking-for-custom" : "can-help-with-custom";
  const toggle = (key: string) => {
    onChange(value.includes(key) ? value.filter((item) => item !== key) : [...value, key].slice(0, 4));
    setCustomError(undefined);
  };
  const addCustom = () => {
    const label = customValue.trim().replace(/\s+/gu, " ");
    if (!label) return;
    if (label.split(" ").length > 4) {
      setCustomError("Не больше четырёх слов");
      return;
    }
    const matchingOption = options.find((item) => item.label.toLocaleLowerCase("ru-RU") === label.toLocaleLowerCase("ru-RU"));
    const key = matchingOption?.key || `${CUSTOM_COLLABORATION_PREFIX}${label}`;
    const duplicate = value.some((item) => collaborationValueLabel(item, options).toLocaleLowerCase("ru-RU") === label.toLocaleLowerCase("ru-RU"));
    if (duplicate) {
      setCustomError("Такой вариант уже добавлен");
      return;
    }
    if (value.length >= 4) {
      setCustomError("Можно добавить до четырёх вариантов");
      return;
    }
    onChange([...value, key]);
    setCustomValue("");
    setCustomError(undefined);
  };
  const customValues = value.filter((item) => item.toLocaleLowerCase("ru-RU").startsWith(CUSTOM_COLLABORATION_PREFIX));
  return (
    <fieldset className="collaboration-picker">
      <legend>{legend}</legend>
      <p>{description}</p>
      <div className="collaboration-picker__options">
        {options.map((option) => {
          const selected = value.includes(option.key);
          return <button aria-pressed={selected} className={selected ? "collaboration-option collaboration-option--selected" : "collaboration-option"} disabled={!selected && value.length >= 4} key={option.key} onClick={() => toggle(option.key)} type="button">{selected && <Icon name="check" size={14} />}{option.label}</button>;
        })}
        {customValues.map((item) => {
          const label = collaborationValueLabel(item, options);
          return <button aria-label={`Удалить «${label}»`} aria-pressed={true} className="collaboration-option collaboration-option--selected collaboration-option--custom" key={item} onClick={() => toggle(item)} type="button">{label}<Icon name="close" size={13} /></button>;
        })}
      </div>
      <div className="collaboration-picker__custom">
        <label htmlFor={customInputId}>Свой вариант</label>
        <div className="collaboration-picker__custom-row">
          <input id={customInputId} maxLength={64} placeholder={customPlaceholder} value={customValue} onChange={(event) => { setCustomValue(event.target.value); setCustomError(undefined); }} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addCustom(); } }} />
          <button className="secondary secondary--fit" disabled={!customValue.trim() || value.length >= 4} onClick={addCustom} type="button"><Icon name="plus" size={16} />Добавить</button>
        </div>
      </div>
      {customError && <small className="collaboration-picker__error" role="alert">{customError}</small>}
      <small>{value.length} из 4 вариантов · заполнять необязательно · свой вариант — до 4 слов</small>
    </fieldset>
  );
}

export function PublicMemberDetail({ member, onBack }: { member: PublicMemberProfile; onBack: () => void }) {
  const telegramUrl = member.username ? `https://t.me/${encodeURIComponent(member.username.replace(/^@/, ""))}` : undefined;
  return (
    <section className="page detail-page member-detail">
      <button className="back" onClick={onBack} type="button"><Icon name="arrow" />Назад</button>
      <MemberAvatar member={member} large />
      <span className="eyebrow">Участник ITAM</span>
      <h1>{member.display_name}</h1>
      {member.educational_group && <p className="member-detail__group">Группа {member.educational_group}</p>}
      {member.bio && <p className="body-copy preline">{member.bio}</p>}
      {(member.looking_for.length > 0 || member.can_help_with.length > 0) && (
        <div className="member-collaboration-detail">
          {member.looking_for.length > 0 && <section><strong>Ищу в ITAM</strong><div className="collaboration-badges">{member.looking_for.map((tag) => <span className="collaboration-badge collaboration-badge--looking" key={tag.key}>{tag.label}</span>)}</div></section>}
          {member.can_help_with.length > 0 && <section><strong>Могу помочь с</strong><div className="collaboration-badges">{member.can_help_with.map((tag) => <span className="collaboration-badge collaboration-badge--help" key={tag.key}>{tag.label}</span>)}</div></section>}
        </div>
      )}
      {member.communication_topics.length > 0 && <><SectionHeading title="Можно пообщаться о" /><div className="tag-list member-tags">{member.communication_topics.map((topic) => <span key={topic}>{topic}</span>)}</div></>}
      {member.club_positions.length > 0 && <><SectionHeading title="В клубах" /><div className="member-position-list">{member.club_positions.map((position) => <div className="member-position" key={`${position.club_id}-${position.title}`}>{position.logo_url ? <img src={position.logo_url} alt="" loading="lazy" /> : <span><Icon name="users" /></span>}<div><strong>{position.club_title}</strong><small>{position.title}</small></div></div>)}</div></>}
      {member.achievements.length > 0 && <><SectionHeading title="Достижения" /><div className="achievement-grid">{member.achievements.map((achievement) => <article className="achievement-card" key={achievement.slug}>{achievement.image_url && <img src={achievement.image_url} alt="" loading="lazy" />}<strong>{achievement.title}</strong>{achievement.has_levels && <small className="achievement-card__level">Уровень {achievement.level}{achievement.level_label ? ` · ${achievement.level_label}` : ""}</small>}{achievement.description && <p>{achievement.description}</p>}{achievement.reason && <small className="achievement-card__reason">{achievement.reason}</small>}</article>)}</div></>}
      {telegramUrl && <a className="primary primary--fit member-contact" href={telegramUrl} target="_blank" rel="noopener noreferrer"><Icon name="send" />Написать в Telegram</a>}
    </section>
  );
}

function PublicMemberCard({ member, lookingFor, canHelpWith, onOpen }: { member: PublicMemberSummary; lookingFor: string; canHelpWith: string; onOpen: () => void }) {
  const lookingTag = member.looking_for.find((tag) => tag.key === lookingFor) || member.looking_for[0];
  const helpTag = member.can_help_with.find((tag) => tag.key === canHelpWith) || member.can_help_with[0];
  return (
    <button className="member-card" onClick={onOpen} type="button">
      <MemberAvatar member={member} />
      <span className="member-card__identity">
        <strong>{member.display_name}</strong>
        <small>{member.educational_group ? `Группа ${member.educational_group}` : member.username ? `@${member.username}` : "Участник ITAM"}</small>
        {member.club_positions.length > 0 && <span className="member-card__position">{member.club_positions[0].title} · {member.club_positions[0].club_title}</span>}
        {(lookingTag || helpTag) && (
          <span className="member-card__collaboration">
            {lookingTag && <span className="collaboration-badge collaboration-badge--looking"><small>Ищу</small>{lookingTag.label}</span>}
            {helpTag && <span className="collaboration-badge collaboration-badge--help"><small>Помогу с</small>{helpTag.label}</span>}
          </span>
        )}
        {member.communication_topics.length > 0 && <span className="tag-list member-card__tags">{member.communication_topics.slice(0, 2).map((topic) => <span key={topic}>{topic}</span>)}</span>}
      </span>
      <Icon className="member-card__chevron" name="chevron" size={16} />
    </button>
  );
}

export function PeopleView({ onDetailChange }: { onDetailChange: (open: boolean) => void }) {
  const [query, setQuery] = useState("");
  const [members, setMembers] = useState<PublicMemberSummary[]>([]);
  const [facets, setFacets] = useState<CollaborationFacets>({ looking_for: [], can_help_with: [] });
  const [lookingFor, setLookingFor] = useState("");
  const [canHelpWith, setCanHelpWith] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selected, setSelected] = useState<PublicMemberProfile>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();

  useEffect(() => {
    let active = true;
    void api.memberFacets()
      .then((items) => { if (active) setFacets(items); })
      .catch(() => undefined);
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      void api.members(query.trim(), lookingFor, canHelpWith)
        .then((items) => { if (active) { setMembers(items); setError(undefined); } })
        .catch((reason) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось найти участников"); })
        .finally(() => { if (active) setLoading(false); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [canHelpWith, lookingFor, query]);

  useEffect(() => {
    onDetailChange(Boolean(selected));
    return () => onDetailChange(false);
  }, [onDetailChange, selected]);

  useEffect(() => {
    if (!selected) return;
    return acquireTelegramBackButton(() => setSelected(undefined));
  }, [selected]);

  const openMember = async (userId: number) => {
    try {
      setSelected(await api.member(userId));
      void api.track("member_profile_opened", "member", userId);
      window.scrollTo(0, 0);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось открыть профиль");
    }
  };

  const activeFilterCount = Number(Boolean(lookingFor)) + Number(Boolean(canHelpWith));
  const hasSearch = Boolean(query.trim() || activeFilterCount);
  const lookingOptions = facets.looking_for.filter((item) => item.count > 0 || item.key === lookingFor);
  const helpOptions = facets.can_help_with.filter((item) => item.count > 0 || item.key === canHelpWith);
  const resetFilters = () => { setLookingFor(""); setCanHelpWith(""); };

  if (selected) return <PublicMemberDetail member={selected} onBack={() => setSelected(undefined)} />;
  return (
    <section className="page people-page">
      <div className="page-title"><span className="eyebrow">Сообщество ITAM</span><h1>Найдите своих</h1><p>Ищите одногруппников, участников клубов и людей с похожими интересами</p></div>
      <label className="search-field"><Icon name="search" /><span className="visually-hidden">Поиск участников</span><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Имя, группа, клуб или интерес" /></label>
      <p className="directory-privacy-note"><Icon name="lock" size={16} />Здесь видны только участники, которые сами открыли профиль</p>
      <div className="member-filter-toolbar">
        <button aria-expanded={filtersOpen} className={activeFilterCount ? "member-filter-trigger member-filter-trigger--active" : "member-filter-trigger"} onClick={() => setFiltersOpen((value) => !value)} type="button"><span><Icon name="search" size={18} /><span><strong>Подобрать по запросу</strong><small>Кого ищут и с чем готовы помочь</small></span></span><span>{activeFilterCount || <Icon name="chevron" size={16} />}</span></button>
        {activeFilterCount > 0 && <button className="text-action" onClick={resetFilters} type="button">Сбросить</button>}
      </div>
      {filtersOpen && <div className="member-filter-panel">{lookingOptions.length > 0 && <section><div><strong>Ищут в ITAM</strong><small>Людей для общения, учёбы и проектов</small></div><div className="chips member-filter-chips">{lookingOptions.map((item) => <button aria-pressed={lookingFor === item.key} className={lookingFor === item.key ? "chip chip--active" : "chip"} key={item.key} onClick={() => { setLookingFor((value) => value === item.key ? "" : item.key); hapticSelection(); }} type="button">{item.label}<span>{item.count}</span></button>)}</div></section>}{helpOptions.length > 0 && <section><div><strong>Могут помочь с</strong><small>Опыт и навыки участников</small></div><div className="chips member-filter-chips">{helpOptions.map((item) => <button aria-pressed={canHelpWith === item.key} className={canHelpWith === item.key ? "chip chip--active" : "chip"} key={item.key} onClick={() => { setCanHelpWith((value) => value === item.key ? "" : item.key); hapticSelection(); }} type="button">{item.label}<span>{item.count}</span></button>)}</div></section>}{lookingOptions.length === 0 && helpOptions.length === 0 && <p className="member-filter-empty">Плашки появятся, когда участники укажут их в анкете профиля.</p>}</div>}
      {error && <p className="form-message error-text" role="alert">{error}</p>}
      <SectionHeading title={hasSearch ? "Результаты" : "Участники"} caption={`${members.length} ${pluralize(members.length, "профиль", "профиля", "профилей")}`} />
      {loading ? <LoadingState label="Ищем участников…" /> : <div className="member-grid">{members.map((member) => <PublicMemberCard canHelpWith={canHelpWith} key={member.user_id} lookingFor={lookingFor} member={member} onOpen={() => void openMember(member.user_id)} />)}</div>}
      {!loading && members.length === 0 && <EmptyState icon="search" title={hasSearch ? "Никого не нашли" : "Открытых профилей пока нет"} text={hasSearch ? "Измените запрос или сбросьте фильтры." : "Каталог наполнится, когда участники подтвердят видимость профиля."} action={activeFilterCount > 0 ? <button className="secondary secondary--fit" onClick={resetFilters} type="button">Сбросить фильтры</button> : undefined} />}
    </section>
  );
}
