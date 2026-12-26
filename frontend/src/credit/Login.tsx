import { useEffect, useState } from 'react';
import { BrandLogo, Icon } from '../ui';
import { api } from './api';
import { Field, Notice, useAction } from './shared';

type Ready = { state: string; token: string };
type SetupInfo = { name: string; login: string };

export function Login({ onLogin }: { onLogin: (token: string) => void }) {
  const [setupToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get('password-setup') || '');
  const [setup, setSetup] = useState<SetupInfo>(), [setupError, setSetupError] = useState('');
  const [login, setLogin] = useState(''), [password, setPassword] = useState(''), [repeat, setRepeat] = useState('');
  const [challenge, setChallenge] = useState<{ url: string; poll_token: string }>();
  const [expired, setExpired] = useState(false);
  const action = useAction();
  useEffect(() => {
    if (!setupToken) return;
    // The secret stays in memory; it never becomes a query parameter or Referer.
    history.replaceState(null, '', location.pathname + location.search);
    let active = true;
    api<SetupInfo>('/login/password/setup-info', { setup_token: setupToken })
      .then(value => { if (active) { setSetup(value); setLogin(value.login); } })
      .catch(error => { if (active) setSetupError(error.message); });
    return () => { active = false; };
  }, [setupToken]);
  useEffect(() => {
    if (!challenge) return;
    let active = true, polling = false;
    const timer = setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const result = await api<Ready>('/login/poll', { poll_token: challenge.poll_token });
        if (active && result.token) onLogin(result.token);
      } catch { if (active) setExpired(true); clearInterval(timer); }
      finally { polling = false; }
    }, 2500);
    return () => { active = false; clearInterval(timer); };
  }, [challenge]);
  return <main className="ac-root ac-login">
    <span className="ac-brand"><BrandLogo /><span>Достижения</span></span>
    <div className="ac-card">
      <p className="ac-eyebrow">Комиссия по перезачётам</p>
      <h1>{setupToken ? 'Создать пароль' : 'Войти в кабинет'}</h1>
      {setupToken && !setup && !setupError && <Notice>Проверяем ссылку…</Notice>}
      {setupError && <><Notice error>{setupError}</Notice><a href={location.pathname + location.search}>Ко входу в кабинет</a></>}
      {(!setupToken || setup) && <form className="ac-form ac-password-form" onSubmit={event => {
        event.preventDefault();
        void action.run(async () => {
          if (setupToken && password !== repeat) throw new Error('Пароли не совпадают. Введите их ещё раз.');
          const result = await api<Ready>(setupToken ? '/login/password/setup' : '/login/password',
            setupToken ? { setup_token: setupToken, password } : { login, password });
          setPassword(''); setRepeat(''); onLogin(result.token);
        });
      }}>
        {setup && <p>{setup.name}</p>}
        <Field label="Логин"><input name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required maxLength={64} readOnly={!!setupToken} value={login} onChange={event => setLogin(event.target.value)} /></Field>
        <Field label={setupToken ? 'Новый пароль' : 'Пароль'} hint={setupToken ? 'От 12 до 128 символов.' : undefined}>
          <input name="password" type="password" autoComplete={setupToken ? 'new-password' : 'current-password'} required minLength={setupToken ? 12 : undefined} maxLength={128} value={password} onChange={event => setPassword(event.target.value)} />
        </Field>
        {setupToken && <Field label="Повторите пароль"><input name="password-confirmation" type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={repeat} onChange={event => setRepeat(event.target.value)} /></Field>}
        {action.feedback}
        <button disabled={action.busy}>{action.busy ? 'Входим…' : setupToken ? 'Сохранить пароль и войти' : 'Войти'}</button>
      </form>}
      {!setupToken && <>
        <div className="ac-login-actions"><button className="ac-secondary" disabled={action.busy} onClick={() => void action.run(async () => {
          setExpired(false); setChallenge(await api('/login', {}));
        })}><Icon name="send" size={18} />{challenge ? 'Начать вход через Telegram заново' : 'Войти через Telegram'}</button>
          {challenge && !expired && <a className="ac-button" href={challenge.url} target="_blank" rel="noreferrer">Подтвердить вход в боте <Icon name="external" size={16} /></a>}
        </div>
        {challenge && !expired && <Notice>Подтвердите вход в Telegram и вернитесь в эту вкладку. Ссылка действует пять минут.</Notice>}
        {expired && <Notice error>Ссылка истекла или вход не завершён. Начните заново.</Notice>}
        <small>Чтобы получить логин или восстановить пароль, обратитесь к администратору перезачётов.</small>
      </>}
    </div>
  </main>;
}
