import { useEffect, useState } from "react";
import { adminApi as api } from "./api";
import type { UserLookup, AchievementAward, AchievementDefinition, AchievementLevel } from "../types";
import { EmptyState, formatDateTime, Icon, SectionHeading } from "../ui";
import { ImageUploadField, TelegramUserPicker, countRu, slugify } from "./shared";

function AchievementLevelsEditor({
  levels,
  onChange,
}: {
  levels: AchievementLevel[];
  onChange: (levels: AchievementLevel[]) => void;
}) {
  const update = (index: number, patch: Partial<AchievementLevel>) =>
    onChange(
      levels.map((level, levelIndex) =>
        levelIndex === index ? { ...level, ...patch } : level,
      ),
    );
  return (
    <fieldset className="admin-fieldset achievement-levels-editor">
      <legend>Уровни ачивки</legend>
      <p className="inline-hint">
        При повышении профиль участника получит подпись и изображение нового
        уровня.
      </p>
      <div className="achievement-level-list">
        {levels.map((level, index) => (
          <section className="achievement-level-editor" key={level.level}>
            <header>
              <span className="step-number">{level.level}</span>
              <strong>Уровень {level.level}</strong>
              {levels.length > 1 && index === levels.length - 1 && (
                <button
                  className="ghost-button"
                  type="button"
                  onClick={() => onChange(levels.slice(0, -1))}
                >
                  Удалить уровень
                </button>
              )}
            </header>
            <label>
              Подпись уровня
              <input
                maxLength={100}
                placeholder={`Например, ${level.level === 1 ? "Участник" : "Эксперт"}`}
                value={level.label}
                onChange={(event) =>
                  update(index, { label: event.target.value })
                }
              />
            </label>
            <ImageUploadField
              label="Изображение"
              value={level.image_url || ""}
              onChange={(value) => update(index, { image_url: value || null })}
              hint="Заменит изображение предыдущего уровня в профиле"
            />
          </section>
        ))}
      </div>
      <button
        className="secondary secondary--fit"
        type="button"
        onClick={() =>
          onChange([
            ...levels,
            {
              level: levels.length + 1,
              label: `Уровень ${levels.length + 1}`,
              image_url: null,
            },
          ])
        }
      >
        <Icon name="plus" />
        Добавить уровень
      </button>
    </fieldset>
  );
}

function AchievementAdminRow({
  achievement,
  onUpdated,
}: {
  achievement: AchievementDefinition;
  onUpdated: (achievement: AchievementDefinition) => void;
}) {
  const [title, setTitle] = useState(achievement.title);
  const [description, setDescription] = useState(achievement.description);
  const [visibility, setVisibility] =
    useState<AchievementDefinition["visibility"]>(achievement.visibility);
  const [status, setStatus] =
    useState<AchievementDefinition["status"]>(achievement.status);
  const [hasLevels, setHasLevels] = useState(achievement.has_levels);
  const [levels, setLevels] = useState<AchievementLevel[]>(achievement.levels);
  const [imageUrl, setImageUrl] = useState(
    achievement.image_url || achievement.levels[0]?.image_url || "",
  );
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const updated = await api.updateAchievement(achievement.id, {
        title: title.trim(),
        description: description.trim(),
        visibility,
        status,
        has_levels: hasLevels,
        image_url: hasLevels ? levels[0]?.image_url || null : imageUrl || null,
        levels: hasLevels ? levels : [],
      });
      onUpdated(updated);
      setMessage("Изменения сохранены");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось сохранить ачивку",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <details className="admin-disclosure achievement-admin-row">
      <summary>
        <span className="achievement-admin-thumb">
          {(hasLevels ? levels[0]?.image_url || achievement.image_url : imageUrl) ? (
            <img src={(hasLevels ? levels[0]?.image_url || achievement.image_url : imageUrl) || ""} alt="" />
          ) : (
            <Icon name="trophy" />
          )}
        </span>
        <span>
          <strong>{achievement.title}</strong>
          <small>
            {hasLevels ? countRu(levels.length, "уровень", "уровня", "уровней") : "без уровней"} · {status === "published" ? "опубликована" : status === "draft" ? "черновик" : "архив"}
          </small>
        </span>
        <Icon name="chevron" />
      </summary>
      <form className="admin-form admin-form--inside" onSubmit={(event) => void save(event)}>
        <label>
          Название
          <input required minLength={2} maxLength={256} value={title} onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label>
          Описание
          <textarea maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} />
        </label>
        <div className="form-grid">
          <label>
            Видимость в профиле
            <select value={visibility} onChange={(event) => setVisibility(event.target.value as AchievementDefinition["visibility"])}>
              <option value="public">Показывать участникам</option>
              <option value="private">Только в админке</option>
            </select>
          </label>
          <label>
            Публикация
            <select value={status} onChange={(event) => setStatus(event.target.value as AchievementDefinition["status"])}>
              <option value="draft">Черновик</option>
              <option value="published">Опубликована</option>
              <option value="archived">Архив</option>
            </select>
          </label>
        </div>
        <label className="checkbox-label option-card">
          <input
            type="checkbox"
            checked={hasLevels}
            onChange={(event) => {
              const enabled = event.target.checked;
              if (!enabled && !imageUrl && levels[0]?.image_url) setImageUrl(levels[0].image_url);
              if (enabled && !levels.length) setLevels([{ level: 1, label: "Первый уровень", image_url: imageUrl || null }]);
              setHasLevels(enabled);
            }}
          />
          <span><strong>Уровни</strong><small>{hasLevels ? "Повторная выдача повышает уровень ачивки" : "Ачивка выдаётся один раз без повышения"}</small></span>
        </label>
        {hasLevels ? (
          <AchievementLevelsEditor levels={levels} onChange={setLevels} />
        ) : (
          <ImageUploadField label="Изображение ачивки" value={imageUrl} onChange={setImageUrl} />
        )}
        <button className="primary" disabled={busy || !title.trim() || (hasLevels && !levels.length)} type="submit">
          <Icon name="check" />
          {busy ? "Сохраняем…" : "Сохранить ачивку"}
        </button>
        {message && <p className="form-message" role="status">{message}</p>}
      </form>
    </details>
  );
}

export function AchievementsManager() {
  const [tab, setTab] = useState<"award" | "catalog">("award");
  const [achievements, setAchievements] = useState<AchievementDefinition[]>([]);
  const [selectedUser, setSelectedUser] = useState<UserLookup>();
  const [userAwards, setUserAwards] = useState<AchievementAward[]>([]);
  const [achievementId, setAchievementId] = useState("");
  const [reason, setReason] = useState("");
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [hasLevels, setHasLevels] = useState(true);
  const [imageUrl, setImageUrl] = useState("");
  const [levels, setLevels] = useState<AchievementLevel[]>([
    { level: 1, label: "Первый уровень", image_url: null },
  ]);
  const [visibility, setVisibility] = useState<AchievementDefinition["visibility"]>("public");
  const [status, setStatus] = useState<AchievementDefinition["status"]>("draft");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const loadAchievements = async () => {
    try {
      setAchievements(await api.achievements());
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось загрузить ачивки");
    }
  };
  useEffect(() => { void loadAchievements(); }, []);
  useEffect(() => {
    if (!selectedUser) {
      setUserAwards([]);
      return;
    }
    void api.userAchievementAwards(selectedUser.id)
      .then(setUserAwards)
      .catch((error) => setMessage(error instanceof Error ? error.message : "Не удалось загрузить ачивки участника"));
  }, [selectedUser]);
  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(undefined);
    try {
      const created = await api.createAchievement({
        community_id: 1,
        slug,
        title: title.trim(),
        description: description.trim(),
        image_url: hasLevels ? levels[0]?.image_url || null : imageUrl || null,
        visibility,
        award_mode: "manual",
        rule: {},
        status,
        has_levels: hasLevels,
        levels: hasLevels ? levels : [],
      });
      setAchievements((items) => [...items, created].sort((left, right) => left.title.localeCompare(right.title, "ru")));
      setTitle("");
      setSlug("");
      setSlugTouched(false);
      setDescription("");
      setHasLevels(true);
      setImageUrl("");
      setLevels([{ level: 1, label: "Первый уровень", image_url: null }]);
      setStatus("draft");
      setVisibility("public");
      setMessage(created.status === "published" ? "Ачивка опубликована" : "Черновик ачивки создан");
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Не удалось создать ачивку");
    } finally {
      setBusy(false);
    }
  };
  const progress = async () => {
    if (!selectedUser || !achievementId || reason.trim().length < 2) return;
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await api.progressAchievement(Number(achievementId), selectedUser.id, reason.trim());
      setMessage(result.action === "promoted" ? `Уровень повышен до ${result.current_level}` : "Ачивка выдана");
      setReason("");
      setUserAwards(await api.userAchievementAwards(selectedUser.id));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Не удалось выдать ачивку");
    } finally {
      setBusy(false);
    }
  };
  const chosenAchievement = achievements.find((item) => item.id === Number(achievementId));
  const chosenAward = userAwards.find((item) => item.achievement_id === Number(achievementId));
  const nextLevel = chosenAward ? chosenAward.current_level + 1 : 1;
  const atMaximum = Boolean(chosenAchievement && chosenAward && (
    !chosenAchievement.has_levels || nextLevel > chosenAchievement.levels.length
  ));
  return (
    <>
      <SectionHeading title="Ачивки" caption="Каталог, выдача и история" />
      <div className="chips admin-filter-chips" role="tablist" aria-label="Раздел ачивок">
        <button className={tab === "award" ? "chip chip--active" : "chip"} aria-selected={tab === "award"} onClick={() => setTab("award")} role="tab" type="button">Выдача</button>
        <button className={tab === "catalog" ? "chip chip--active" : "chip"} aria-selected={tab === "catalog"} onClick={() => setTab("catalog")} role="tab" type="button">Каталог <span>{achievements.length}</span></button>
      </div>
      {message && <p className="form-message" role="status">{message}</p>}
      {tab === "award" && (
        <>
          <section className="people-picker achievement-user-picker">
            <div className="people-picker__heading"><div><span className="step-number">1</span><strong>Выберите участника</strong></div><small>По имени, @username, группе или Telegram ID.</small></div>
            <TelegramUserPicker
              selected={selectedUser}
              onChange={setSelectedUser}
              searchUsers={api.achievementUsers}
              label="Найти участника"
              selectLabel="Выбрать"
              clearLabel="Сменить"
              helperText="Выберите участника, чтобы выдать ачивку или повысить её уровень."
            />
          </section>
          {selectedUser && (
            <section className="admin-form achievement-award-panel">
              <div className="people-picker__heading"><div><span className="step-number">2</span><strong>Выдайте ачивку</strong></div><small>Для уровневой ачивки повторная выдача повышает уровень.</small></div>
              <label>
                Ачивка
                <select value={achievementId} onChange={(event) => setAchievementId(event.target.value)}>
                  <option value="">Выберите опубликованную ачивку</option>
                  {achievements.filter((item) => item.status === "published").map((item) => (
                    <option key={item.id} value={item.id}>{item.title}</option>
                  ))}
                </select>
              </label>
              <label>
                {chosenAchievement?.has_levels && chosenAward ? "За что повышается уровень" : "За что выдаётся ачивка"}
                <textarea minLength={2} maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Например: провёл мастер-класс для участников клуба" />
                <small>Участник увидит эту подпись в своём профиле.</small>
              </label>
              <button className="primary" disabled={busy || !achievementId || reason.trim().length < 2 || atMaximum} type="button" onClick={() => void progress()}>
                <Icon name={chosenAward ? "sparkles" : "trophy"} />
                {chosenAchievement && !chosenAchievement.has_levels
                  ? chosenAward ? "Ачивка уже выдана" : "Выдать ачивку"
                  : atMaximum ? "Максимальный уровень" : chosenAward ? `Повысить до уровня ${nextLevel}` : "Выдать первый уровень"}
              </button>
            </section>
          )}
          {selectedUser && userAwards.length > 0 && (
            <>
              <SectionHeading title="Ачивки участника" caption={`${userAwards.length} активно`} />
              <div className="achievement-award-list">
                {userAwards.map((award) => (
                  <article className="achievement-award-card" key={award.id}>
                    <span className="achievement-admin-thumb">{award.current_image_url ? <img src={award.current_image_url} alt="" /> : <Icon name="trophy" />}</span>
                    <span><strong>{award.achievement_title}</strong>{award.has_levels && <small>Уровень {award.current_level} из {award.max_level}{award.current_level_label ? ` · ${award.current_level_label}` : ""}</small>}<p>{award.reason}</p></span>
                    {award.history && <details><summary>История · {award.history.length}</summary><ol>{award.history.map((item) => <li key={item.id}><strong>{item.action === "promoted" ? `Повышение до уровня ${item.level}` : item.action === "granted" ? "Ачивка выдана" : "Ачивка отозвана"}</strong><span>{formatDateTime(item.created_at)}{item.actor_name ? ` · ${item.actor_name}` : ""}</span>{item.reason && <p>{item.reason}</p>}</li>)}</ol></details>}
                  </article>
                ))}
              </div>
            </>
          )}
        </>
      )}
      {tab === "catalog" && (
        <>
          <details className="admin-disclosure">
            <summary><span className="admin-disclosure__icon"><Icon name="plus" /></span><span><strong>Новая ачивка</strong><small>Добавьте описание, изображение и уровни при необходимости</small></span><Icon name="chevron" /></summary>
            <form className="admin-form admin-form--inside" onSubmit={(event) => void create(event)}>
              <div className="form-grid">
                <label>Название<input required minLength={2} maxLength={256} value={title} onChange={(event) => { setTitle(event.target.value); if (!slugTouched) setSlug(slugify(event.target.value)); }} /></label>
                <label>Адрес ачивки<input required pattern="[a-z0-9][a-z0-9-]+" value={slug} onChange={(event) => { setSlug(event.target.value); setSlugTouched(true); }} /></label>
              </div>
              <label>Описание<textarea maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
              <div className="form-grid">
                <label>Видимость в профиле<select value={visibility} onChange={(event) => setVisibility(event.target.value as AchievementDefinition["visibility"])}><option value="public">Показывать участникам</option><option value="private">Только в админке</option></select></label>
                <label>Публикация<select value={status} onChange={(event) => setStatus(event.target.value as AchievementDefinition["status"])}><option value="draft">Черновик</option><option value="published">Опубликована</option><option value="archived">Архив</option></select></label>
              </div>
              <label className="checkbox-label option-card">
                <input
                  type="checkbox"
                  checked={hasLevels}
                  onChange={(event) => {
                    const enabled = event.target.checked;
                    if (!enabled && !imageUrl && levels[0]?.image_url) setImageUrl(levels[0].image_url);
                    if (enabled && !levels.length) setLevels([{ level: 1, label: "Первый уровень", image_url: imageUrl || null }]);
                    setHasLevels(enabled);
                  }}
                />
                <span><strong>Уровни</strong><small>{hasLevels ? "Повторная выдача повышает уровень ачивки" : "Ачивка выдаётся один раз без повышения"}</small></span>
              </label>
              {hasLevels ? (
                <AchievementLevelsEditor levels={levels} onChange={setLevels} />
              ) : (
                <ImageUploadField label="Изображение ачивки" value={imageUrl} onChange={setImageUrl} />
              )}
              <button className="primary" disabled={busy || !title.trim() || !slug || (hasLevels && !levels.length)} type="submit"><Icon name="plus" />{busy ? "Создаём…" : "Создать ачивку"}</button>
            </form>
          </details>
          <SectionHeading title="Каталог ачивок" caption={`${achievements.length} создано`} />
          {achievements.map((achievement) => <AchievementAdminRow achievement={achievement} key={achievement.id} onUpdated={(updated) => setAchievements((items) => items.map((item) => item.id === updated.id ? updated : item))} />)}
          {!achievements.length && <EmptyState icon="trophy" title="Ачивок пока нет" text="Создайте первую ачивку и добавьте ей уровни." />}
        </>
      )}
    </>
  );
}
