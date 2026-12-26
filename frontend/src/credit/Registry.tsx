import { useEffect, useState } from 'react';
import { api, dateLabel, download, type Access, type Campaign, type ExportJob, type RecordItem } from './api';
import { Field, Notice, Status, useAction } from './shared';
import { RecordList } from './Student';
import { Viewer } from './Viewer';
import { groupDirection, matchesRegistry, normalizedGroup, type RegistryFilters } from './registryFilters';

const emptyFilters: RegistryFilters = { student_ids: [], groups: [], directions: [], status: '', source: '' };
export function Registry({ campaign, access, generation }: { campaign: Campaign; access: Access; generation: number }) {
  const [records, setRecords] = useState<RecordItem[]>([]), [filters, setFilters] = useState<RegistryFilters>(emptyFilters);
  const [allCampaigns, setAllCampaigns] = useState(false), [query, setQuery] = useState(''), [selected, setSelected] = useState('');
  const [loading, setLoading] = useState(true), [error, setError] = useState(''), [format, setFormat] = useState('xlsx');
  const [jobs, setJobs] = useState<ExportJob[]>([]), [jobGeneration, setJobGeneration] = useState(0), [jobError, setJobError] = useState('');
  const action = useAction();
  useEffect(() => {
    let active = true; setLoading(true); setError(''); setSelected('');
    api<RecordItem[]>('/records?staff=true&kind=achievement' + (allCampaigns ? '' : '&campaign_id=' + campaign.id))
      .then(rows => { if (active) setRecords(rows); }).catch(e => { if (active) setError(e.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [campaign.id, allCampaigns, generation]);
  useEffect(() => {
    let active = true, pending = false;
    async function load() {
      if (pending) return; pending = true;
      try { const rows = await api<ExportJob[]>('/exports?campaign_id=' + campaign.id); if (active) { setJobs(rows.filter(j => j.format !== 'docx')); setJobError(''); } }
      catch (e) { if (active) setJobError(e instanceof Error ? e.message : 'Не удалось получить выгрузки'); }
      finally { pending = false; }
    }
    void load(); const timer = setInterval(() => void load(), 5000);
    return () => { active = false; clearInterval(timer); };
  }, [campaign.id, jobGeneration]);
  function change<K extends keyof RegistryFilters>(key: K, value: RegistryFilters[K]) { setFilters(f => ({ ...f, [key]: value })); setSelected(''); }
  const directions = [...new Set(records.map(r => groupDirection(r.data.educational_group || r.educational_group)).filter(Boolean))].sort();
  const groups = [...new Set(records.filter(r => !filters.directions.length || filters.directions.includes(groupDirection(r.data.educational_group || r.educational_group))).map(r => normalizedGroup(r.data.educational_group || r.educational_group)))].sort((a, b) => a.localeCompare(b, 'ru', { numeric: true }));
  const candidates = records.filter(r => matchesRegistry(r, { ...filters, student_ids: [] }));
  const students = [...new Map(candidates.map(r => [r.student_id, { id: r.student_id, name: r.private_fio || r.data.name || r.name, group: r.data.educational_group || r.educational_group }])).values()].sort((a, b) => a.name.localeCompare(b.name, 'ru'));
  const shownStudents = students.filter(s => (s.name + ' ' + s.group).toLocaleLowerCase('ru').includes(query.trim().toLocaleLowerCase('ru')));
  const filtered = records.filter(r => matchesRegistry(r, filters));
  const index = filtered.findIndex(r => r.id === selected);
  if (selected) return <Viewer key={selected} id={selected} staff readOnly position={index >= 0 ? { index, total: filtered.length } : undefined} onClose={() => setSelected('')} onChanged={() => {}} previous={index > 0 ? () => setSelected(filtered[index - 1].id) : undefined} next={index >= 0 && index < filtered.length - 1 ? () => setSelected(filtered[index + 1].id) : undefined} />;
  return <>
    <div className="ac-title-row"><div><p className="ac-eyebrow">Только просмотр</p><h1>Реестр достижений</h1></div><span>Достижений: {filtered.length} · студентов: {new Set(filtered.map(r => r.student_id)).size}</span></div>
    <p>Откройте карточку или выгрузите достижения выбранных студентов вместе с подтверждениями.</p>
    {access.role === 'reader' && <Notice>{access.all_submissions ? 'Доступны все отправленные достижения в пределах назначенных вам студентов и групп. Решения и данные изменять нельзя.' : 'Доступны подтверждённые достижения в пределах назначенных вам студентов и групп.'}</Notice>}
    <section className="ac-card ac-form" aria-label="Фильтры достижений">
      <label className="ac-check"><input type="checkbox" checked={allCampaigns} onChange={e => setAllCampaigns(e.target.checked)} />Все семестры</label>
      <div className="ac-columns"><Field label="Направление" hint="Код в начале учебной группы, например БИВТ или БПМ."><select value={filters.directions[0] || ''} onChange={e => { setFilters(f => ({ ...f, directions: e.target.value ? [e.target.value] : [], groups: [], student_ids: [] })); }}><option value="">Все направления</option>{directions.map(d => <option key={d}>{d}</option>)}</select></Field>
      <Field label="Учебная группа"><select value={filters.groups[0] || ''} onChange={e => { setFilters(f => ({ ...f, groups: e.target.value ? [e.target.value] : [], student_ids: [] })); }}><option value="">Все группы</option>{groups.map(g => <option key={g}>{g}</option>)}</select></Field>
      <Field label="Статус"><select value={filters.status} onChange={e => change('status', e.target.value)}><option value="">Все статусы</option>{['review', 'revision', 'approved', 'finalized', 'rejected'].map(s => <option key={s} value={s}>{({ review: 'На рассмотрении', revision: 'На доработке', approved: 'Подтверждены', finalized: 'В распоряжении', rejected: 'Отклонены' } as Record<string, string>)[s]}</option>)}</select></Field>
      <Field label="Источник"><select value={filters.source} onChange={e => change('source', e.target.value)}><option value="">Все источники</option><option value="student">Заявки студентов</option><option value="acm">ACM</option><option value="section">Секция</option><option value="other">Другие списки</option></select></Field></div>
      <Field label="Найти студента" hint="Поиск помогает выбрать студентов. Чтобы ограничить выгрузку, отметьте их в списке ниже."><input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="ФИО или группа" /></Field>
      <div className="ac-toolbar"><strong>{filters.student_ids.length ? `Выбрано студентов: ${filters.student_ids.length}` : 'Все студенты по фильтру'}</strong><button className="ac-secondary" disabled={!shownStudents.length} onClick={() => change('student_ids', [...new Set([...filters.student_ids, ...shownStudents.map(s => s.id)])])}>Выбрать найденных ({shownStudents.length})</button>{!!filters.student_ids.length && <button className="ac-text-button" onClick={() => change('student_ids', [])}>Снять выбор</button>}</div>
      <div className="ac-registry-students" aria-label="Выбор студентов">{shownStudents.map(s => <label className="ac-check" key={s.id}><input type="checkbox" checked={filters.student_ids.includes(s.id)} onChange={e => change('student_ids', e.target.checked ? [...filters.student_ids, s.id] : filters.student_ids.filter(id => id !== s.id))} /><span>{s.name}<small>{s.group}</small></span></label>)}{!shownStudents.length && <p>Студенты не найдены.</p>}</div>
      <button className="ac-text-button" onClick={() => { setFilters(emptyFilters); setQuery(''); }}>Сбросить фильтры</button>
    </section>
    {loading && <Notice>Загружаем достижения…</Notice>}{error && <Notice error>{error}</Notice>}
    <form className="ac-card ac-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { const result = await api<ExportJob>('/exports', { campaign_id: campaign.id, all_campaigns: allCampaigns, format, ...filters }); setJobs(rows => [{ ...result, format, created_at: new Date().toISOString(), error: '' }, ...rows]); setJobGeneration(n => n + 1); }, 'Выгрузка поставлена в очередь. Файл появится ниже.'); }}>
      <h2>Записей в выгрузке: {filtered.length}</h2><Field label="Формат"><select value={format} onChange={e => setFormat(e.target.value)}><option value="xlsx">Excel · таблица со всеми сведениями</option><option value="csv">CSV · для обработки данных</option>{(access.role !== 'reader' || access.can_download) && <option value="zip">ZIP · Excel, оригиналы подтверждений и ссылки</option>}</select></Field>
      {action.feedback}<button disabled={action.busy || loading || !!error || !filtered.length}>Сформировать выгрузку</button>
    </form>
    <details className="ac-card" open={jobs.some(j => j.state === 'pending' || j.state === 'running')}><summary>Готовые файлы и очередь выгрузок</summary>{jobError && <Notice error>{jobError}</Notice>}{!jobs.length && <p>Выгрузок пока нет.</p>}{jobs.map(j => <div className="ac-registry-job" key={j.id}><div><strong>{j.format.toUpperCase()} · {j.count} записей</strong><p>{dateLabel(j.created_at)}</p><Status value={j.state} />{j.error && <Notice error>{j.error}</Notice>}</div>{j.state === 'ready' && <button disabled={action.busy} onClick={() => void action.run(() => download(`/exports/${j.id}/download`, `Достижения-${j.id}.${j.format}`))}>Скачать</button>}{j.state === 'failed' && <button disabled={action.busy} onClick={() => void action.run(async () => { await api(`/exports/${j.id}/retry`, {}); setJobGeneration(n => n + 1); })}>Повторить сборку</button>}</div>)}</details>
    {!loading && !error && <RecordList records={filtered} onOpen={setSelected} />}
  </>;
}
