import { useEffect, useState } from 'react';
import { BrandLogo, Icon, type IconName } from '../ui';
import { api, dateLabel, setCreditToken, type Bootstrap, type Catalog, type RecordItem, type Student } from './api';
import { CampaignSettings, ExportPanel, ImportLists, NotificationPanel, StaffSettings } from './AdminSettings';
import { matchesCatalogQuery, sortCatalogItems } from './catalogMatch';
import { CatalogEditor, Field, Notice, useAction, useCatalog } from './shared';
import { RecordList, SubjectForm } from './Student';
import { Viewer } from './Viewer';
import { Registry } from './Registry';
import { AcmReview } from './AcmReview';
import { isAcmBasis } from './selectionState';
import { queueNavigation } from './reviewQueue';
import { Login } from './Login';
import './credit.css';

function CreditBrand() {
  return <span className="ac-brand"><BrandLogo /><span>Достижения</span></span>;
}

const pageIcons: Record<string, IconName> = { registry: 'archive', queue: 'trophy', acm: 'users', students: 'users', catalog: 'book', exports: 'archive', imports: 'plus', settings: 'calendar', staff: 'admin', notifications: 'bell' };

function CatalogPanel({ campaign, admin }: { campaign: number; admin: boolean }) {
  const [kind, setKind] = useState<'course' | 'competition'>('course'), [edit, setEdit] = useState<Catalog | 'new'>(), [query, setQuery] = useState('');
  const [mergeSourceId, setMergeSourceId] = useState<string>(''), [mergeTargetId, setMergeTargetId] = useState<string>('');
  const catalog = useCatalog(campaign, kind);
  const mergeAction = useAction();
  const sortedItems = sortCatalogItems(catalog.items);
  const visibleItems = sortedItems.filter(c => matchesCatalogQuery(c, query));

  function openMerge(source: Catalog) {
    const candidates = sortedItems.filter(t => t.id !== source.id && (!source.verified || t.verified));
    setMergeSourceId(source.id);
    setMergeTargetId(candidates[0]?.id || '');
  }

  return <><div className="ac-title-row"><h1>Справочники</h1><button onClick={() => setEdit('new')}>Добавить</button></div><div className="ac-toolbar"><select aria-label="Справочник" value={kind} onChange={e => { setKind(e.target.value as typeof kind); setEdit(undefined); setMergeSourceId(''); }}><option value="course">Предметы, преподаватели и ограничения</option><option value="competition">Соревнования</option></select><input aria-label="Поиск в справочнике" placeholder="Название, синоним или преподаватель" value={query} onChange={e => setQuery(e.target.value)} /></div>{catalog.error && <Notice error>{catalog.error}</Notice>}{mergeAction.feedback}
    {edit && <CatalogEditor key={edit === 'new' ? kind : edit.id} campaign={campaign} kind={kind} admin={admin} item={edit === 'new' ? undefined : edit} onCancel={() => setEdit(undefined)} onSaved={() => { catalog.refresh(); setEdit(undefined); }} />}
    {visibleItems.map(c => {
      const mergeTargets = sortedItems.filter(t => t.id !== c.id && (!c.verified || t.verified));
      const isMerging = mergeSourceId === c.id;
      return <div className="ac-card" key={c.id}>
        <div className="ac-title-row"><h3>{c.data.name}</h3><span className={c.verified ? 'ac-status ac-status--approved' : 'ac-status ac-status--revision'}>{c.verified ? 'Проверено комиссией' : 'Нужно проверить'}</span></div>
        <p>{kind === 'course' ? c.data.teacher : dateLabel(c.data.held_on)}</p>
        {!!c.data.aliases?.length && <p className="ac-aliases">Синонимы: {c.data.aliases.join(', ')}</p>}
        {c.data.restricted && <Notice>{c.data.benefit}<p className="ac-prewrap">{c.data.conditions}</p></Notice>}
        {admin && <div className="ac-actions">
          <button className="ac-secondary" onClick={() => setEdit(c)}>Проверить / изменить</button>
          {mergeTargets.length > 0 && <button type="button" className="ac-secondary" onClick={() => isMerging ? setMergeSourceId('') : openMerge(c)}>{isMerging ? 'Скрыть объединение' : 'Объединить дубль'}</button>}
        </div>}
        {admin && isMerging && <div className="ac-merge-panel">
          <Field label="Слить с карточкой" hint="Заявки перейдут на неё, старое название станет синонимом.">
            <select value={mergeTargetId} onChange={e => setMergeTargetId(e.target.value)}>
              {mergeTargets.map(t => <option key={t.id} value={t.id}>{t.verified ? '✓ ' : ''}{t.data.name} · {kind === 'course' ? t.data.teacher : dateLabel(t.data.held_on)}</option>)}
            </select>
          </Field>
          <div className="ac-actions">
            <button type="button" disabled={mergeAction.busy || !mergeTargetId} onClick={() => void mergeAction.run(async () => {
              const res = await api<{ relinked_records: number; invalidated_records: number }>(`/catalog/${kind}/${c.id}/merge?campaign_id=${campaign}`, { target_id: mergeTargetId });
              setMergeSourceId('');
              catalog.refresh();
              return res;
            }, 'Дубль объединён, заявки перепривязаны')}>Объединить</button>
            <button type="button" className="ac-secondary" disabled={mergeAction.busy} onClick={() => setMergeSourceId('')}>Отмена</button>
          </div>
        </div>}
      </div>;
    })}
  </>;
}

function StudentProfile({ id, admin, onOpen, onBack }: { id: string; admin: boolean; onOpen: (id: string) => void; onBack: () => void }) {
  const [candidates, setCandidates] = useState<Student[]>([]), [targetId, setTargetId] = useState('');
  const [student, setStudent] = useState<Student>(), [records, setRecords] = useState<RecordItem[]>([]), [semester, setSemester] = useState('all'), [generation, setGeneration] = useState(0);
  const action = useAction();
  useEffect(() => { void action.run(async () => { const [all, rows] = await Promise.all([api<Student[]>('/students'), api<RecordItem[]>('/records?staff=true&student_id=' + id)]); setStudent(all.find(s => s.id === id)); setCandidates(all.filter(s => s.user_id && s.id !== id)); setRecords(rows); }); }, [id, generation]);
  const semesters = Array.from(new Map(records.map(r => [r.campaign_id, r.campaign_title])).entries());
  return <><button className="ac-secondary" onClick={onBack}>← Назад</button><p className="ac-eyebrow">Профиль студента · история всех семестров</p><h1>{student?.name || 'Профиль студента'}</h1><p>{student?.educational_group} {student?.department ? '· ' + student.department : ''}</p><small>ID: {id}</small>
    <div className="ac-metrics"><div><strong>{records.filter(r => r.kind === 'achievement').length}</strong><span>Достижений и оснований</span></div><div><strong>{records.filter(r => r.kind === 'subject' && ['approved', 'finalized'].includes(r.status)).length}</strong><span>Согласовано предметов</span></div><div><strong>{semesters.length}</strong><span>Семестров в истории</span></div></div>
    <Field label="Семестр"><select value={semester} onChange={e => setSemester(e.target.value)}><option value="all">Все семестры</option>{semesters.map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></Field><RecordList records={records.filter(r => semester === 'all' || String(r.campaign_id) === semester)} onOpen={onOpen} />
    {admin && student && <details className="ac-card"><summary>Привязка профиля и область доступа кафедры</summary><form className="ac-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { await api('/students/' + id, { user_id: student.user_id, educational_group: student.educational_group, department: student.department }); setGeneration(n => n + 1); }, 'Профиль обновлён'); }}><Field label="Telegram ID студента" hint="Проверьте личность перед привязкой. Не подбирайте аккаунт только по имени."><input type="number" min={1} value={student.user_id || ''} onChange={e => setStudent(s => s ? { ...s, user_id: Number(e.target.value) || null } : s)} /></Field><Field label="Учебная группа"><input required value={student.educational_group} onChange={e => setStudent(s => s ? { ...s, educational_group: e.target.value } : s)} /></Field><Field label="Кафедра"><input value={student.department} onChange={e => setStudent(s => s ? { ...s, department: e.target.value } : s)} /></Field><button disabled={action.busy}>Сохранить привязку</button></form>{!student.user_id && <form className="ac-form ac-card" onSubmit={e => { e.preventDefault(); void action.run(async () => { await api('/students/' + id + '/merge', { target_id: targetId }); onBack(); }, 'Профили объединены'); }}><h3>Связать с существующим профилем</h3><p>Проверьте ФИО, группу и Telegram ID. Все записи этого студента из списка будут перенесены в выбранный профиль.</p><Field label="Существующий профиль"><select required value={targetId} onChange={e => setTargetId(e.target.value)}><option value="">Выберите профиль</option>{candidates.map(s => <option key={s.id} value={s.id}>{s.name} · {s.educational_group} · {s.user_id}</option>)}</select></Field><button disabled={action.busy || !targetId}>Подтвердить личность и объединить</button></form>}</details>}{action.feedback}
  </>;
}

function Cabinet({ boot, reload, logout }: { boot: Bootstrap; reload: () => void; logout: () => void }) {
  const [campaignId, setCampaignId] = useState(boot.campaigns[0]?.id || 0), [page, setPage] = useState(new URLSearchParams(location.search).get('view') === 'achievements' || boot.access?.role === 'reader' ? 'registry' : new URLSearchParams(location.search).get('view') === 'acm' ? 'acm' : 'queue'), [records, setRecords] = useState<RecordItem[]>([]), [students, setStudents] = useState<Student[]>([]), [generation, setGeneration] = useState(0);
  const [reviewQueue, setReviewQueue] = useState<string[]>([]);
  const [selected, setSelected] = useState(new URLSearchParams(location.search).get('record') || ''), [profile, setProfile] = useState(''), [subject, setSubject] = useState<{ parent: RecordItem; item?: RecordItem }>(), [query, setQuery] = useState(''), [status, setStatus] = useState(boot.access?.role === 'reader' ? '' : 'review'), [kind, setKind] = useState('all'), [error, setError] = useState('');
  const access = boot.access!, admin = access.role === 'administrator', campaign = boot.campaigns.find(c => c.id === campaignId);
  useEffect(() => {
    if (page === 'registry') return;
    let active = true;
    Promise.all([api<RecordItem[]>('/records?staff=true' + (campaignId ? '&campaign_id=' + campaignId : '')), api<Student[]>('/students')]).then(([r, s]) => { if (active) { setRecords(r); setStudents(s); setError(''); } }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [campaignId, generation, page]);
  function refresh() { setGeneration(n => n + 1); }
  function navigate(to: string) { setPage(to); setSelected(''); setProfile(''); setSubject(undefined); setReviewQueue([]); setQuery(''); }
  const filtered = records.filter(r => (!status || r.status === status) && (kind === 'all' || kind === r.kind) && (r.name + ' ' + r.educational_group + ' ' + r.data.competition?.name + ' ' + r.data.course?.name).toLowerCase().includes(query.toLowerCase()));
  // Keep the opened queue after a decision removes a row from the status filter.
  useEffect(() => {
    if (selected && !reviewQueue.length && filtered.some(r => r.id === selected)) setReviewQueue(filtered.map(r => r.id));
  }, [selected, records, status, kind, query, reviewQueue.length]);
  function openRecord(id: string) { setReviewQueue(filtered.map(r => r.id)); setSelected(id); }
  const navigation = queueNavigation(reviewQueue, selected);
  const readOnlyMode = new URLSearchParams(location.search).get('view') === 'achievements' || access.role === 'reader';
  const acmCount = new Set(records.filter(isAcmBasis).map(r => r.student_id)).size;
  const pages = readOnlyMode ? [['registry', 'Реестр достижений']] : [['registry', 'Просмотр и выгрузка'], ['queue', 'Рассмотрение'], ['acm', 'ACM MISIS' + (acmCount ? ` · ${acmCount}` : '')], ['students', 'Студенты'], ['catalog', 'Справочники'], ['exports', 'Выгрузки'], ...(admin ? [['imports', 'Списки секций'], ['settings', 'Семестр и комиссия'], ['staff', 'Сотрудники'], ['notifications', 'Уведомления']] : [])];
  return <div className={"ac-root ac-portal" + (selected && page !== 'registry' && !subject ? ' ac-portal--reviewing' : '')}><header className="ac-portal-header"><a href="./credit.html" aria-label="Достижения — главная"><CreditBrand /></a><span>Кабинет комиссии и кафедр</span></header><aside className="ac-sidebar"><div className="ac-identity"><span className="ac-identity-icon"><Icon name="user" /></span><div><p>{boot.name}</p><small>{admin ? 'Администратор' : access.role === 'reviewer' ? 'Комиссия' : 'Представитель кафедры'}</small></div></div><nav aria-label="Разделы кабинета">{pages.map(([key, label]) => <button key={key} aria-current={page === key ? 'page' : undefined} onClick={() => navigate(key)}><span className="ac-nav-icon"><Icon name={pageIcons[key]} size={19} /></span><span>{label}</span><Icon name="chevron" size={15} className="ac-nav-chevron" /></button>)}</nav>{readOnlyMode && access.role !== 'reader' && <a className="ac-text-button" href="./credit.html">К кабинету комиссии</a>}<button className="ac-secondary ac-logout" onClick={logout}><Icon name="arrow" size={17} />Выйти</button></aside><main className="ac-main"><div className="ac-topbar"><select aria-label="Семестр" value={campaignId} onChange={e => { setCampaignId(Number(e.target.value)); setSelected(''); setProfile(''); setSubject(undefined); setReviewQueue([]); }}>{!boot.campaigns.length && <option value={0}>Семестр не создан</option>}{boot.campaigns.map(c => <option value={c.id} key={c.id}>{c.title}</option>)}</select><span>{readOnlyMode ? 'Только просмотр и выгрузка' : 'Отдельный кабинет достижений'}</span><button className="ac-secondary" onClick={() => { reload(); refresh(); }}>Обновить</button></div>{error && <Notice error>{error}</Notice>}
    {page === 'acm' && campaign && !readOnlyMode && <div hidden={!!selected || !!profile || !!subject}><AcmReview key={campaign.id} campaignId={campaign.id} generation={generation} onOpen={id => { const queue = records.filter(isAcmBasis).map(r => r.id); setReviewQueue(queue.includes(id) ? queue : [id]); setSelected(id); }} /></div>}
    {page === 'registry' && campaign ? <Registry key={campaign.id} campaign={campaign} access={access} generation={generation} />
      : subject && campaign ? <SubjectForm campaign={boot.campaigns.find(c => c.id === subject.parent.campaign_id)!} parent={subject.parent} item={subject.item} imported onCancel={() => setSubject(undefined)} onDone={id => { setSubject(undefined); setSelected(id); refresh(); }} />
      : selected ? <Viewer key={selected} id={selected} staff admin={admin} reviewerId={boot.user_id} position={navigation.index >= 0 ? navigation : undefined} onClose={() => setSelected('')} onProfile={id => { setProfile(id); setSelected(''); }} onChanged={refresh} onAcmCheck={!readOnlyMode ? () => navigate('acm') : undefined} previous={navigation.previous ? () => setSelected(navigation.previous!) : undefined} next={navigation.next ? () => setSelected(navigation.next!) : undefined} onSubject={admin ? r => { const child = records.find(c => c.parent_id === r.id && !['rejected', 'cancelled'].includes(c.status)); if (child && child.status !== 'revision') setSelected(child.id); else { setSubject({ parent: r, item: child }); setSelected(''); } } : undefined} />
      : profile ? <StudentProfile id={profile} admin={admin} onOpen={openRecord} onBack={() => setProfile('')} />
      : page === 'acm' && campaign && !readOnlyMode ? null
      : page === 'staff' && admin ? <StaffSettings />
      : page === 'notifications' && admin ? <NotificationPanel />
      : (page === 'settings' || page === 'new') && admin ? <><button className="ac-secondary" onClick={() => navigate(page === 'new' ? 'settings' : 'new')}>{page === 'new' ? 'К текущему семестру' : '+ Новый семестр'}</button><CampaignSettings key={page + ':' + (campaign?.version || 0)} campaign={page === 'new' ? undefined : campaign} ownId={boot.user_id} onSaved={id => { if (id) { setCampaignId(id); if (page === 'new') setPage('settings'); } reload(); refresh(); }} /></>
      : !campaign ? <div className="ac-empty"><span className="ac-empty-icon"><Icon name="calendar" size={28} /></span><h2>Семестр ещё не создан</h2>{admin && <button onClick={() => navigate('new')}><Icon name="plus" size={18} />Создать семестр</button>}</div>
      : page === 'catalog' ? <CatalogPanel key={campaign.id} campaign={campaign.id} admin={admin} />
      : page === 'imports' && admin ? <ImportLists key={campaign.id} campaign={campaign} onImported={refresh} />
      : page === 'exports' ? <ExportPanel campaign={campaign} access={access} />
      : page === 'students' ? <><h1>Студенты</h1><Field label="Найти студента"><input placeholder="ФИО или группа" value={query} onChange={e => setQuery(e.target.value)} /></Field><div className="ac-record-list">{students.filter(s => (s.name + s.educational_group).toLowerCase().includes(query.toLowerCase())).map(s => <button className="ac-record-card" key={s.id} onClick={() => setProfile(s.id)}><strong>{s.name}</strong><span>{s.educational_group} · {s.department || 'Кафедра не указана'}</span></button>)}</div></>
      : <><div className="ac-title-row"><div><p className="ac-eyebrow">{campaign.title}</p><h1>Достижения и предметы</h1></div><span>{filtered.length} записей</span></div><div className="ac-metrics">{[['review', 'Ожидают решения'], ['revision', 'На доработке'], ['approved', 'Подтверждены']].map(([value, label]) => <button key={value} onClick={() => setStatus(value)}><strong>{records.filter(r => r.status === value).length}</strong><span>{label}</span></button>)}</div><div className="ac-filters"><Field label="Поиск"><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Студент, группа, соревнование" /></Field><Field label="Этап"><select value={kind} onChange={e => setKind(e.target.value)}><option value="all">Оба этапа</option><option value="achievement">Достижения</option><option value="subject">Предметы</option></select></Field><Field label="Статус"><select value={status} onChange={e => setStatus(e.target.value)}><option value="">Все статусы</option><option value="review">На рассмотрении</option><option value="revision">Нужно исправить</option><option value="approved">Подтверждены</option><option value="finalized">В распоряжении</option><option value="rejected">Отклонены</option><option value="cancelled">Отменены</option></select></Field></div><RecordList records={filtered} onOpen={openRecord} /></>}
  </main></div>;
}

export default function Portal() {
  const [token, setToken] = useState(() => sessionStorage.getItem('itam-credit-session') || ''), [boot, setBoot] = useState<Bootstrap>(), [error, setError] = useState(''), [generation, setGeneration] = useState(0);
  useEffect(() => {
    setCreditToken(token || undefined); setError('');
    if (!token) return;
    let active = true;
    api<Bootstrap>('/bootstrap').then(v => { if (active) { if (!v.access) setError('Доступ к кабинету достижений не назначен. Обратитесь к администратору.'); else setBoot(v); } }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [token, generation]);
  function login(value: string) { sessionStorage.setItem('itam-credit-session', value); setToken(value); }
  function logout() { void api('/logout', {}).catch(() => {}); sessionStorage.removeItem('itam-credit-session'); setCreditToken(undefined); setToken(''); setBoot(undefined); }
  if (!token) return <Login onLogin={login} />;
  if (error) return <main className="ac-root ac-login"><Notice error>{error}</Notice><button onClick={logout}>Войти заново</button></main>;
  if (!boot) return <main className="ac-root ac-login"><Notice>Открываем кабинет…</Notice></main>;
  return <Cabinet boot={boot} reload={() => setGeneration(n => n + 1)} logout={logout} />;
}
