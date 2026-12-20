import { useEffect, useState } from "react";

import { adminApi as api } from "./api";
import type { PrivacyRequest, UserFeedback } from "../types";
import { FeedbackRatings } from "./FeedbackRatings";
import { EmptyState, formatDateTime, Icon, SectionHeading, StatusPill, statusLabels } from "../ui";

export function PrivacyManager() {
  const [items, setItems] = useState<PrivacyRequest[]>([]);
  const [feedback, setFeedback] = useState<UserFeedback[]>([]);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [feedbackNotes, setFeedbackNotes] = useState<Record<number, string>>(
    {},
  );
  const [message, setMessage] = useState<string>();
  const load = () =>
    void Promise.all([api.adminPrivacyRequests(), api.adminFeedback()])
      .then(([privacyItems, feedbackItems]) => {
        setItems(privacyItems);
        setFeedback(feedbackItems);
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить обращения",
        ),
      );
  useEffect(load, []);
  const review = async (
    item: PrivacyRequest,
    status: "in_progress" | "completed" | "rejected",
  ) => {
    try {
      const updated = await api.reviewPrivacyRequest(item.id, {
        status,
        resolution_note: notes[item.id] || item.resolution_note,
      });
      setItems((values) =>
        values.map((value) => (value.id === item.id ? updated : value)),
      );
      setMessage("Статус запроса сохранён в аудит");
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось обновить запрос",
      );
    }
  };
  const reviewFeedback = async (
    item: UserFeedback,
    status: "in_progress" | "resolved" | "closed",
  ) => {
    try {
      const updated = await api.reviewFeedback(item.id, {
        status,
        resolution_note: feedbackNotes[item.id] || item.resolution_note,
      });
      setFeedback((values) =>
        values.map((value) => (value.id === item.id ? updated : value)),
      );
      setMessage(
        status === "in_progress"
          ? "Обращение взято в работу"
          : "Статус обращения сохранён",
      );
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось обновить обращение",
      );
    }
  };
  const typeLabels: Record<string, string> = {
    access: "Доступ к данным",
    attendance_appeal: "Апелляция по посещению / баллам",
    correction: "Исправление данных",
    deletion: "Удаление данных",
  };
  const feedbackStatusLabels: Record<UserFeedback["status"], string> = {
    new: "Новое",
    in_progress: "В работе",
    resolved: "Решено",
    closed: "Закрыто",
  };
  return (
    <>
      <SectionHeading
        title="Фидбэк и ошибки"
        caption="Сообщения, отправленные из профиля"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <div className="admin-list">
        {feedback.map((item) => (
          <article
            className="admin-row admin-row--stacked feedback-admin-row"
            key={item.id}
          >
            <div>
              <StatusPill
                tone={
                  item.status === "resolved"
                    ? "success"
                    : item.status === "closed"
                      ? "neutral"
                      : "warning"
                }
              >
                {feedbackStatusLabels[item.status]}
              </StatusPill>
              <strong>
                {item.feedback_type === "bug_report"
                  ? "Ошибка"
                  : "Идея и впечатление"}{" "}
                · {item.user_name || item.user_id}
              </strong>
              <small>
                {formatDateTime(item.created_at)} · пользователь {item.user_id}
                {item.event_title ? ` · ${item.event_title}` : ""}
              </small>
              {item.username && (
                <a
                  className="feedback-admin-contact"
                  href={`https://t.me/${item.username}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <Icon name="send" size={15} />@{item.username}
                </a>
              )}
              <FeedbackRatings item={item} />
              {item.message && <p className="feedback-admin-message">{item.message}</p>}
            </div>
            <label>
              Комментарий команды
              <textarea
                value={feedbackNotes[item.id] ?? item.resolution_note}
                onChange={(event) =>
                  setFeedbackNotes((values) => ({
                    ...values,
                    [item.id]: event.target.value,
                  }))
                }
                placeholder="Что проверили или исправили"
              />
            </label>
            <div className="row-actions">
              {item.status === "new" && (
                <button
                  type="button"
                  onClick={() => void reviewFeedback(item, "in_progress")}
                >
                  Взять в работу
                </button>
              )}
              {!["resolved", "closed"].includes(item.status) && (
                <>
                  <button
                    className="button-accent-subtle"
                    type="button"
                    onClick={() => void reviewFeedback(item, "resolved")}
                  >
                    <Icon name="check" size={16} />
                    Решено
                  </button>
                  <button
                    type="button"
                    onClick={() => void reviewFeedback(item, "closed")}
                  >
                    Закрыть
                  </button>
                </>
              )}
            </div>
          </article>
        ))}
      </div>
      {!feedback.length && (
        <EmptyState
          icon="send"
          title="Сообщений пока нет"
          text="Фидбэк и сообщения об ошибках появятся здесь."
        />
      )}
      <SectionHeading
        title="Запросы о данных"
        caption="Удаление не выполняется автоматически: сначала проверка и решение ответственного"
      />
      <div className="admin-list">
        {items.map((item) => (
          <article className="admin-row admin-row--stacked" key={item.id}>
            <div>
              <StatusPill
                tone={
                  item.status === "completed"
                    ? "success"
                    : item.status === "rejected"
                      ? "neutral"
                      : "warning"
                }
              >
                {statusLabels[item.status] || item.status}
              </StatusPill>
              <strong>
                {typeLabels[item.request_type]} ·{" "}
                {item.user_name || item.user_id}
              </strong>
              <small>
                {formatDateTime(item.created_at)} · пользователь {item.user_id}
              </small>
              {item.subject_id && (
                <span>Событие / объект: {item.subject_id}</span>
              )}
              {item.request_message && <p>{item.request_message}</p>}
            </div>
            <label>
              Комментарий решения
              <textarea
                value={notes[item.id] ?? item.resolution_note}
                onChange={(event) =>
                  setNotes((values) => ({
                    ...values,
                    [item.id]: event.target.value,
                  }))
                }
                placeholder="Что проверено и какое действие выполнено"
              />
            </label>
            <div className="row-actions">
              {item.status === "submitted" && (
                <button
                  type="button"
                  onClick={() => void review(item, "in_progress")}
                >
                  Взять в работу
                </button>
              )}
              {!["completed", "rejected"].includes(item.status) && (
                <>
                  <button
                    className="button-accent-subtle"
                    type="button"
                    onClick={() => void review(item, "completed")}
                  >
                    <Icon name="check" size={16} />
                    Завершить
                  </button>
                  <button
                    className="button-danger-subtle"
                    type="button"
                    onClick={() => void review(item, "rejected")}
                  >
                    Отклонить
                  </button>
                </>
              )}
            </div>
          </article>
        ))}
      </div>
      {!items.length && (
        <EmptyState
          icon="lock"
          title="Запросов пока нет"
          text="Запросы на доступ, исправление и удаление появятся здесь."
        />
      )}
    </>
  );
}

