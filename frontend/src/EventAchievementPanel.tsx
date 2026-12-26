import { useEffect, useRef, useState } from "react";
import { adminApi as api } from "./admin/api";
import type { AchievementDefinition, EventDetails, EventAwardPreview } from "./types";
import { Icon, LoadingState } from "./ui";

export function EventAchievementPanel({ event }: { event: EventDetails }) {
  const [items, setItems] = useState<AchievementDefinition[]>([]);
  const [loading, setLoading] = useState(true);
  const [achievementId, setAchievementId] = useState("");
  const [audience, setAudience] = useState<"registered" | "attended" | "feedback">("attended");
  const [reason, setReason] = useState(`Участие в «${event.title}»`);
  const [preview, setPreview] = useState<EventAwardPreview>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const inFlight = useRef(false);
  const generation = useRef(0);

  useEffect(() => {
    const current = ++generation.current;
    setLoading(true);
    void api.achievements().then((result) => { if (current === generation.current) setItems(result); })
      .catch((error) => { if (current === generation.current) setMessage(error instanceof Error ? error.message : "Не удалось загрузить ачивки"); })
      .finally(() => { if (current === generation.current) setLoading(false); });
    return () => { generation.current += 1; };
  }, [event.id]);

  useEffect(() => {
    if (!preview) return;
    const timer = window.setTimeout(() => setPreview(undefined), preview.expires_in * 1000);
    return () => window.clearTimeout(timer);
  }, [preview]);

  const perform = async (action: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    const current = generation.current;
    setBusy(true);
    setMessage(undefined);
    try { await action(); }
    catch (error) {
      if (current === generation.current) {
        setMessage(error instanceof Error ? error.message : "Не удалось выдать ачивку. Попробуйте ещё раз.");
        setPreview(undefined);
      }
    } finally {
      inFlight.current = false;
      if (current === generation.current) setBusy(false);
    }
  };

  const prepare = () => perform(async () => {
    const current = generation.current;
    const result = await api.previewEventAward(event.id, { achievement_id: Number(achievementId), audience, reason: reason.trim() });
    if (current === generation.current) setPreview(result);
  });
  const confirm = () => perform(async () => {
    if (!preview) return;
    const current = generation.current;
    const result = await api.confirmEventAward(event.id, preview.preview_id);
    if (current !== generation.current) return;
    setPreview(undefined);
    setMessage(`Выдано: ${result.awarded}. Уже были у участников: ${result.skipped}.`);
  });
  const create = () => perform(async () => {
    const current = generation.current;
    const result = await api.createAchievement({
      community_id: event.community_id, slug: `${event.slug.slice(0, 45)}-participant-${crypto.randomUUID().slice(0, 8)}`,
      title: title.trim(), description: description.trim(), image_url: null, visibility: "public",
      award_mode: "manual", rule: { event_id: event.id }, status: "published", has_levels: false, levels: [],
    });
    if (current !== generation.current) return;
    setItems((previous) => [...previous, result]);
    setAchievementId(String(result.id)); setCreating(false); setPreview(undefined);
    setMessage("Ачивка создана. Выберите получателей и проверьте выдачу.");
  });

  return <section className="event-admin-section event-awards" aria-label="Ачивки мероприятия">
    <SectionTitle />
    {loading && <LoadingState label="Загружаем ачивки…" />}
    <fieldset disabled={busy || loading} className="admin-fieldset">
      <legend>Что и кому выдать</legend>
      <label>Ачивка<select value={achievementId} onChange={(e) => { setAchievementId(e.target.value); setPreview(undefined); }}>
        <option value="">Выберите ачивку</option>
        {items.filter((item) => item.community_id === event.community_id && item.status === "published").map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select></label>
      <button type="button" className="secondary" onClick={() => setCreating((value) => !value)}>{creating ? "Закрыть создание" : "Создать ачивку"}</button>
      {creating && <div className="event-awards__create">
        <label>Название<input value={title} minLength={2} maxLength={256} onChange={(e) => setTitle(e.target.value)} /></label>
        <label>Описание<textarea value={description} maxLength={4000} onChange={(e) => setDescription(e.target.value)} /></label>
        <button type="button" disabled={title.trim().length < 2} onClick={() => void create()}>Создать</button>
      </div>}
      <label>Получатели<select value={audience} onChange={(e) => { setAudience(e.target.value as typeof audience); setPreview(undefined); }}>
        <option value="registered">Зарегистрировались</option>
        <option value="attended">Прошли чекин</option>
        <option value="feedback">Оставили отзыв</option>
      </select></label>
      <p className="inline-hint">{audience === "registered" ? "Все активные регистрации, включая новые заявки, лист ожидания и участников команд. Добавившие в планы не включаются."
        : audience === "attended" ? "Все с действующим подтверждённым чекином на любой дате мероприятия, в том числе без регистрации."
        : "Все, кто отправил отзыв об этом мероприятии. Сообщения об ошибках не включаются."}</p>
      <label>Причина выдачи<textarea value={reason} minLength={2} maxLength={2000} onChange={(e) => { setReason(e.target.value); setPreview(undefined); }} /></label>
      <p className="inline-hint">Каждый человек учитывается один раз. Уже выданные ачивки пропускаются, их уровень не меняется.</p>
    </fieldset>
    {preview ? <div className="confirm-panel" role="group" aria-label="Подтверждение выдачи ачивки">
      <Icon name="trophy" /><div><strong>Выдать «{items.find((item) => item.id === Number(achievementId))?.title}»?</strong>
      <p>Получателей: {preview.recipient_count}. Получат ачивку: {preview.to_award}. Уже имеют: {preview.already_awarded}.</p>
      <div className="confirm-panel__actions"><button className="primary" type="button" disabled={busy || preview.to_award === 0} onClick={() => void confirm()}>{busy ? "Выдаём…" : `Выдать ачивку · ${preview.to_award}`}</button>
        <button type="button" disabled={busy} onClick={() => setPreview(undefined)}>Изменить</button></div></div>
    </div> : <button className="primary" type="button" disabled={busy || loading || !achievementId || reason.trim().length < 2} onClick={() => void prepare()}>{busy ? "Считаем…" : "Проверить получателей"}</button>}
    {message && <p className="form-message" role="status">{message}</p>}
  </section>;
}

function SectionTitle() {
  return <div><h2>Ачивки</h2><p>Выберите ачивку и аудиторию. Перед выдачей покажем количество получателей.</p></div>;
}
