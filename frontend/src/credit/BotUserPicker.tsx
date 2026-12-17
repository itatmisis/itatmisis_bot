import { useEffect, useId, useState } from 'react';
import { api, type BotUser } from './api';
import { Field, Notice } from './shared';

export function BotUserPicker({ value, onChange, disabled = false, excluded = [], forCommission = false }: {
  value: number;
  onChange: (userId: number) => void;
  disabled?: boolean;
  excluded?: number[];
  forCommission?: boolean;
}) {
  const id = useId();
  const [selected, setSelected] = useState<BotUser>();
  const [query, setQuery] = useState(''), [editing, setEditing] = useState(false);
  const [results, setResults] = useState<BotUser[]>([]), [loading, setLoading] = useState(false), [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const searching = !value || editing;
  const normalized = query.trim().replace(/^@/, '').trim();

  useEffect(() => {
    let active = true;
    setError(''); setResults([]); setLoading(false);
    if (searching && normalized.length < 2) return;
    setLoading(true);
    const timer = window.setTimeout(() => {
      const path = searching ? '/staff-users?query=' + encodeURIComponent(query.trim()) : '/staff-users?user_id=' + value;
      api<BotUser[]>(path).then(users => {
        if (!active) return;
        if (searching) setResults(users);
        else if (users[0]) setSelected(users[0]);
        else setError('Пользователь больше не найден в боте. Выберите другого.');
      }).catch(() => {
        if (active) setError('Не удалось загрузить пользователей. Попробуйте ещё раз.');
      }).finally(() => { if (active) setLoading(false); });
    }, searching ? 250 : 0);
    return () => { active = false; window.clearTimeout(timer); };
  }, [value, searching, query, retry]);

  function choose(user: BotUser) {
    setSelected(user); setEditing(false); setQuery(''); setResults([]);
    onChange(user.user_id);
  }

  return <div className="ac-user-picker">
    {!searching && selected?.user_id === value && <div className="ac-user-selected"><div><strong>{selected.name}</strong><span>{selected.username ? '@' + selected.username : 'Без Telegram-тега'}{selected.educational_group ? ' · ' + selected.educational_group : ''}</span></div><button type="button" className="ac-text-button" disabled={disabled} onClick={() => setEditing(true)}>Изменить</button></div>}
    {!searching && selected?.user_id !== value && !loading && <button type="button" className="ac-secondary" disabled={disabled} onClick={() => setEditing(true)}>Выбрать пользователя</button>}
    {searching && <>
      <Field label={forCommission ? 'Член комиссии' : 'Пользователь бота'} hint="Введите Telegram-тег с @ или без него. Можно искать и по имени."><input autoComplete="off" maxLength={128} placeholder="@username" value={query} disabled={disabled} aria-controls={id} onChange={e => { setQuery(e.target.value); setResults([]); setError(''); }} /></Field>
      {normalized.length >= 2 && !loading && !error && <div id={id} className="ac-user-results" aria-label="Найденные пользователи">
        {results.map(user => <button type="button" className="ac-user-result" disabled={disabled || excluded.includes(user.user_id)} key={user.user_id} onClick={() => choose(user)}><strong>{user.name}</strong><span>{user.username ? '@' + user.username : 'Без Telegram-тега'}{user.educational_group ? ' · ' + user.educational_group : ''}</span>{excluded.includes(user.user_id) && <small>Уже в комиссии</small>}</button>)}
        {!results.length && <p>Никого не нашли. Проверьте тег. Пользователь должен хотя бы раз открыть ITAM.Bot.</p>}
      </div>}
      {editing && <button type="button" className="ac-text-button" onClick={() => { setEditing(false); setQuery(''); }}>Оставить выбранного</button>}
    </>}
    {loading && <span role="status">{searching ? 'Ищем пользователей…' : 'Загружаем профиль…'}</span>}
    {error && <Notice error>{error}<button type="button" className="ac-secondary" disabled={disabled} onClick={() => setRetry(n => n + 1)}>Повторить</button></Notice>}
    {!searching && forCommission && selected?.user_id === value && !['administrator', 'reviewer'].includes(selected.access_role || '') && <Notice>Для участия в комиссии сначала выдайте этому пользователю роль «Член комиссии» в разделе «Сотрудники».</Notice>}
  </div>;
}
