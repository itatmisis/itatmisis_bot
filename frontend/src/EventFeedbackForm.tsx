import { useEffect, useRef, useState, type FormEvent } from "react";

import { api, ApiError } from "./api";
import type { EventDetails, EventFeedbackRatings } from "./types";
import { Icon } from "./ui";

const ratingQuestions = [
  ["overall_rating", "Мероприятие в целом"],
  ["organization_rating", "Организация"],
  ["usefulness_rating", "Полезность содержания"],
] as const;

export function EventFeedbackForm({ event }: { event: EventDetails }) {
  const [message, setMessage] = useState("");
  const [ratings, setRatings] = useState<EventFeedbackRatings>({
    overall_rating: 0, organization_rating: 0, usefulness_rating: 0, recommendation_rating: 0,
  });
  const ready = Object.values(ratings).every((rating) => typeof rating === "number" && rating > 0)
    && (message.trim().length === 0 || message.trim().length >= 3);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string>();
  const inFlight = useRef(false);
  const active = useRef(true);

  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  const submit = async (submitEvent: FormEvent) => {
    submitEvent.preventDefault();
    if (inFlight.current || sent || !ready) return;
    inFlight.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await api.submitFeedback("feedback", message.trim(), event.id, ratings);
      if (!active.current) return;
      setSent(true);
      void api.track("feedback_submitted", "event", event.id, { action: "feedback", source: "event_card" });
    } catch (reason) {
      if (!active.current) return;
      setError(reason instanceof ApiError && reason.status === 403
        ? (event.feedback_open
          ? "Сейчас не удалось открыть сбор отзывов для этого мероприятия. Уточните у организаторов."
          : "Отзыв доступен участникам с подтверждённым посещением. Если вы были на встрече, обратитесь к организаторам.")
        : "Не удалось отправить отзыв. Попробуйте ещё раз.");
    } finally {
      inFlight.current = false;
      if (active.current) setBusy(false);
    }
  };

  return <section className="feedback-card event-feedback" aria-labelledby={`event-feedback-title-${event.id}`}>
    {sent ? <div className="event-feedback__success" role="status">
      <Icon name="check" /><div><h3 id={`event-feedback-title-${event.id}`}>Отзыв отправлен</h3>
      <p>Спасибо! Организаторы «{event.title}» получат ваш отзыв.</p></div>
    </div> : <>
      <div className="feedback-card__intro"><span className="feedback-card__icon"><Icon name="send" /></span>
        <div><h3 id={`event-feedback-title-${event.id}`}>Отзыв об этом мероприятии</h3>
          <p>Поставьте первые три оценки от 1 (низкая) до 5 (высокая). Отзыв получат организаторы встречи.</p></div>
      </div>
      <form className="feedback-form" onSubmit={(submitEvent) => void submit(submitEvent)}>
        {ratingQuestions.map(([key, label]) => (
          <fieldset className="event-feedback__rating" key={key} disabled={busy}>
            <legend>{label}</legend>
            <div className="event-feedback__stars">
              {[1, 2, 3, 4, 5].map((value) => (
                <label key={value}>
                  <input type="radio" name={key} value={value} required
                    aria-label={value + " из 5"}
                    checked={ratings[key] === value}
                    onChange={() => setRatings((previous) => ({ ...previous, [key]: value }))} />
                  <span aria-hidden="true" className={ratings[key] >= value ? "is-filled" : ""}>
                    {ratings[key] >= value ? "★" : "☆"}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
        ))}
        <label>Впечатления и предложения (необязательно)<textarea minLength={3} maxLength={4000} rows={5}
          value={message} disabled={busy} onChange={(changeEvent) => setMessage(changeEvent.target.value)}
          placeholder="Что запомнилось? Чего не хватило?" />
          <small>{message.length} / 4000</small>
        </label>
        <fieldset className="event-feedback__rating" disabled={busy}>
          <legend>Порекомендуете ли вы другу прийти на это мероприятие в следующий раз?</legend>
          <small>1 — точно нет, 10 — точно да</small>
          <div className="event-feedback__stars feedback-scale">
            {[1,2,3,4,5,6,7,8,9,10].map(value => (
              <label key={value}>
                <input type="radio" required name="recommendation_rating" value={value}
                  checked={ratings.recommendation_rating === value}
                  onChange={() => setRatings(previous => ({ ...previous, recommendation_rating: value }))} />
                <span>{value}</span>
              </label>
            ))}
          </div>
        </fieldset>
        {error && <p className="form-message error-text" role="alert">{error}</p>}
        <button className="primary" disabled={busy || !ready} type="submit">
          <Icon name="send" />{busy ? "Отправляем…" : "Отправить отзыв"}
        </button>
      </form>
    </>}
  </section>;
}
