import { useState, type FormEvent } from "react";

import { api, ApiError } from "../api";
import { hapticNotification } from "../telegram";
import type { User } from "../types";
import { BrandLogo, Icon } from "../ui";

export function VisibilityGate({ user, onComplete }: { user: User; onComplete: (profile: User["profile"]) => void }) {
  const [publicProfile, setPublicProfile] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const save = async (value: boolean) => {
    setBusy(true);
    setError(undefined);
    try {
      const profile = await api.decideProfileVisibility(value);
      onComplete(profile);
      hapticNotification("success");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить выбор");
      hapticNotification("error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="visibility-gate">
      <div className="visibility-gate__panel">
        <BrandLogo />
        <span className="eyebrow">Сообщество начинается со знакомства</span>
        <h1>Найдите своих в ITAM</h1>
        <p className="visibility-gate__lead">Открытый профиль помогает одногруппникам и участникам клубов находить вас по группе, курсу и интересам, видеть достижения и понимать, о чём с вами можно пообщаться.</p>
        <div className="visibility-benefits">
          <span><Icon name="users" /><span><strong>Свои люди рядом</strong><small>Одногруппники, участники клубов и направлений</small></span></span>
          <span><Icon name="search" /><span><strong>Поиск по интересам</strong><small>Темы, обучение и опыт, которыми вы готовы делиться</small></span></span>
          <span><Icon name="trophy" /><span><strong>Достижения и вклад</strong><small>Ачивки и должности в командах клубов</small></span></span>
        </div>
        <button aria-checked={publicProfile} className={`visibility-choice${publicProfile ? " visibility-choice--selected" : ""}`} onClick={() => setPublicProfile((value) => !value)} role="switch" type="button">
          <span><strong>Показывать мой профиль участникам ITAM</strong><small>Только согласившиеся пользователи появляются в поиске</small></span>
          <span className={`switch ${publicProfile ? "switch--on" : ""}`} aria-hidden="true"><span /></span>
        </button>
        <p className="visibility-gate__note"><Icon name="lock" size={15} />Выбор можно изменить в профиле в любой момент.</p>
        {error && <p className="form-message error-text" role="alert">{error}</p>}
        <div className="visibility-gate__actions">
          <button className="primary" disabled={busy} onClick={() => void save(publicProfile)} type="button">{busy ? "Сохраняем…" : "Продолжить"}</button>
          {publicProfile && <button className="ghost-button" disabled={busy} onClick={() => void save(false)} type="button">Оставить профиль закрытым</button>}
        </div>
        <small className="visibility-gate__identity">Вы вошли как {user.profile.public_name || [user.first_name, user.last_name].filter(Boolean).join(" ")}</small>
      </div>
    </main>
  );
}

export function ConsentGate({
  onComplete,
  onSessionExpired
}: {
  onComplete: () => Promise<void>;
  onSessionExpired: () => void;
}) {
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [sessionExpired, setSessionExpired] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!checked || busy) return;
    setBusy(true);
    setError(undefined);
    try {
      await onComplete();
      hapticNotification("success");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        setSessionExpired(true);
        setError("Сессия устарела. Закройте приложение и откройте его снова кнопкой в боте");
      } else {
        setError("Не получилось сохранить согласие. Попробуйте снова");
      }
      hapticNotification("error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="visibility-gate consent-gate">
      <div className="visibility-gate__panel consent-gate__panel">
        <BrandLogo />
        <span className="eyebrow">Перед началом</span>
        <h1>Согласие на обработку персональных данных</h1>
        <p className="visibility-gate__lead">
          Пожалуйста, ознакомьтесь с документом. Согласие нужно для работы бота и приложения.
        </p>
        <form onSubmit={(event) => void submit(event)}>
          <label className={`consent-choice${checked ? " consent-choice--checked" : ""}`}>
            <input
              type="checkbox"
              checked={checked}
              onChange={(event) => setChecked(event.target.checked)}
            />
            <span>
              Я ознакомился(ась) с документом ниже и даю согласие на обработку персональных данных.
            </span>
          </label>
          <a
            className="consent-document"
            href="https://itatmisis.ru/community/legal/consent-personal-data/2026-08-26-v2"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="consent-document__icon"><Icon name="book" /></span>
            <span><strong>Открыть документ</strong><small>Условия обработки персональных данных</small></span>
            <Icon name="chevron" size={18} />
          </a>
          <p className="visibility-gate__note"><Icon name="lock" size={15} />Согласие сохраняется с датой и версией документа.</p>
          {error && <p className="form-message error-text" role="alert">{error}</p>}
          {sessionExpired
            ? <button className="primary" onClick={onSessionExpired} type="button">Закрыть приложение</button>
            : <button className="primary" disabled={!checked || busy} type="submit">{busy ? "Сохраняем…" : "Продолжить"}</button>}
        </form>
      </div>
    </main>
  );
}

export function TelegramSessionExpired({ onClose }: { onClose: () => void }) {
  return (
    <main className="state-screen">
      <div className="state-screen__icon"><Icon name="clock" size={28} /></div>
      <strong>Приложение нужно открыть снова</strong>
      <span>Закройте это окно и снова откройте Mini App кнопкой в боте</span>
      <button className="secondary secondary--fit" onClick={onClose} type="button">Закрыть приложение</button>
    </main>
  );
}
