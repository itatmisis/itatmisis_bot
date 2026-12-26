import { api as communityApi, getSessionToken } from '../api';
import { acquireTelegramBackButton } from '../telegram';
import { SelectionDashboard, TrialRecord } from './Selection';
import { courseKey, isAcmParticipation, selectionIsOpen, subjectChoice, usedCourseKeys } from './selectionState';
import { acceptsCompetition, achievementLabel, isParticipation, subjectBasisLabel } from './achievement';
import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { api, dateLabel, sendFile, type Bootstrap, type Campaign, type Catalog, type Data, type Detail, type Material, type RecordItem } from './api';
import { artifactLinks, attachmentCount, changeMaterialCategory, isEvidence, materialCategories, materialCategory, maxMaterials, removeMaterial, uploadMaterials, type SelectedMaterial } from './materials';
import { achievementLimits, achievementLengthError } from './validation';
import { CatalogPicker } from './CatalogPicker';
import { Field, Notice, Status, useAction, useCatalog } from './shared';
import { Viewer } from './Viewer';
import { MarkdownContent } from '../MarkdownContent';
import { DateInput } from './DateInput';
import { competitionDate, competitionSelection, moscowToday } from './dates';
import './credit.css';

function Rules({ campaign }: { campaign: Campaign }) {
  const courses = useCatalog(campaign.id, 'course');
  return <section className="ac-card"><h2>Правила семестра</h2><MarkdownContent>{campaign.selection_rules || campaign.config.rules}</MarkdownContent><p>Подайте достижение в течение 7 календарных дней после даты мероприятия. Просрочка будет видна комиссии; заявку рассмотрят на общих основаниях.</p><p>За победу или призовое место — один предмет. За два участия в ACM MISIS — один общий предмет. Прибавки по одному предмету не суммируются. {campaign.config.selection_before_review ? 'Предмет можно выбрать до решения по достижению. Предмет и достижение рассматриваются отдельно. Выполнение условий проверим перед итоговым списком' : 'Предмет выбирается после подтверждения достижения, когда откроется прием'}</p><details><summary>Условия преподавателей и возможные ограничения</summary>{courses.error && <Notice error>{courses.error}</Notice>}{courses.items.filter(c => c.verified && c.data.restricted).map(c => <div className="ac-vote" key={c.id}><strong>{c.data.name} · {c.data.teacher}</strong><p>{c.data.benefit}</p><p className="ac-prewrap">{c.data.conditions}</p></div>)}<p>Перед выбором предмета проверьте актуальные условия для своего преподавателя. Они могут отличаться от общих правил.</p></details></section>;
}

export function AchievementForm({ bootstrap, campaign, item, onDone, onCancel }: { bootstrap: Bootstrap; campaign: Campaign; item?: RecordItem; onDone: (id: string) => void; onCancel: () => void }) {
  const [id] = useState(item?.id || crypto.randomUUID());
  const version = useRef(item?.version || 0), uploadLock = useRef(false), fileInput = useRef<HTMLInputElement>(null);
  const initial = item?.data;
  const [data, setData] = useState<Data>({ achievement_type: initial?.achievement_type || 'victory', name: initial?.name || bootstrap.name, educational_group: initial?.educational_group || bootstrap.educational_group, email: initial?.email || '', competition_id: initial?.competition_id || null, won_on: initial?.won_on || competitionDate(initial?.competition?.held_on || ''), result: initial?.result || '', description: initial?.description || '', role: initial?.role || '', team: initial?.team || '', track: initial?.track || '', artifacts: initial?.artifacts || [], file_ids: initial?.file_ids || [], file_categories: initial?.file_categories || {}, primary_file_id: initial?.primary_file_id || null, accepted_rules_version: null });
  const currentData = useRef(data);
  const [artifacts, setArtifacts] = useState(initial?.artifact_text || data.artifacts.join('\n')), artifactInput = useRef(artifacts);
  const linksField = useRef<HTMLTextAreaElement>(null);
  const [accepted, setAccepted] = useState(false), [category, setCategory] = useState(initial?.achievement_type === 'participation' ? 'other' : 'diploma');
  const [selection, setSelection] = useState<Pick<Catalog, 'id' | 'data'> | undefined>(
    initial?.competition_id && initial.competition ? { id: initial.competition_id, data: initial.competition } : undefined
  );
  const [selectedFiles, setSelectedFiles] = useState<SelectedMaterial[]>([]);
  const [listError, setListError] = useState('');
  const [fileError, setFileError] = useState('');
  const [materials, setMaterials] = useState<Material[]>([]);
  const competitions = useCatalog(campaign.id, 'competition'), action = useAction();
  useEffect(() => { if (item) void api<Detail>('/records/' + item.id).then(v => setMaterials(values => [...v.files.filter(f => !values.some(value => value.id === f.id)), ...values])).catch(error => setListError('Не удалось получить список вложений. ' + error.message)); }, [item?.id]);
  function replaceData(updated: Data) { currentData.current = updated; setData(updated); }
  function change<K extends keyof Data>(key: K, value: Data[K]) { replaceData({ ...currentData.current, [key]: value }); }
  const catalog = selection && !competitions.items.some(c => c.id === selection.id)
    ? [...competitions.items, selection] : competitions.items;
  const choices = catalog.filter(c => acceptsCompetition(data.achievement_type, c.data.event_type));
  function selectCompetition(value?: Pick<Catalog, 'id' | 'data'>) {
    setSelection(value);
    replaceData({ ...currentData.current, ...competitionSelection(value) });
  }
  function selectAchievementType(type: NonNullable<Data['achievement_type']>) {
    const current = currentData.current;
    const selected = catalog.find(c => c.id === current.competition_id);
    const clearCompetition = current.competition_id && !acceptsCompetition(type, selected?.data.event_type);
    replaceData({ ...current, ...(clearCompetition ? competitionSelection() : {}), achievement_type: type });
    setCategory(type === 'participation' ? 'other' : 'diploma');
    setFileError('');
  }
  async function save(submit: boolean, updated = currentData.current) {
    const links = artifactLinks(artifactInput.current);
    const lengthError = achievementLengthError({ ...updated, artifacts: links, artifact_text: artifactInput.current });
    if (lengthError) throw new Error(lengthError);
    const record = await api<RecordItem>('/achievements', { id, campaign_id: campaign.id, version: version.current, data: { ...updated, artifacts: links, artifact_text: artifactInput.current, accepted_rules_version: accepted ? campaign.rules_version : null }, submit });
    version.current = record.version;
    if (submit && record.status !== 'review') throw new Error('Заявка осталась в черновике. Повторите отправку комиссии.');
    return record;
  }
  async function saveDraft() {
    const saved = await save(false);
    if (getSessionToken() && (saved.status === 'draft' || saved.status === 'revision')) {
      void communityApi.track('perezachet_draft_saved', 'academic_credit', saved.id);
    }
  }
  function attach(material: Material) {
    const add = (value: Data): Data => ({ ...value, file_ids: [...new Set([...value.file_ids, material.id])], primary_file_id: value.primary_file_id || (isEvidence(material.category) ? material.id : null) });
    return save(false, add(currentData.current)).then(() => {
      replaceData(add(currentData.current));
      setMaterials(values => [...values.filter(f => f.id !== material.id), material]);
    });
  }
  function loadFiles(entries: SelectedMaterial[]) {
    if (action.busy || uploadLock.current || !entries.length) return;
    uploadLock.current = true;
    void action.run(async () => {
      const statuses = new Map<string, SelectedMaterial['status']>();
      try {
        await uploadMaterials(entries, {
          prepare: () => save(false),
          upload: entry => sendFile<Material>(`/records/${id}/files?category=${entry.category}`, entry.file),
          attach,
          changed: entry => { statuses.set(entry.key, entry.status); setSelectedFiles(values => values.map(value => value.key === entry.key ? entry : value)); },
        });
        if ([...statuses.values()].every(status => status === 'saved') && fileInput.current) fileInput.current.value = '';
      } finally { uploadLock.current = false; }
    });
  }
  function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files || []);
    if (!files.length) return;
    event.currentTarget.value = '';
    if (attachmentCount(currentData.current.file_ids, selectedFiles) + files.length > maxMaterials) {
      setFileError('К заявке можно прикрепить до 20 файлов. Выберите меньше файлов или уберите лишние.');
      return;
    }
    const entries: SelectedMaterial[] = files.map(file => ({ key: crypto.randomUUID(), file, category, status: 'queued' }));
    setFileError('');
    setSelectedFiles(values => [...values, ...entries]);
    loadFiles(entries);
  }
  const pendingFiles = selectedFiles.filter(file => file.status !== 'saved');
  const participation = isParticipation(data);
  const dateMax = [campaign.config.ends_on, moscowToday()].filter(Boolean).sort()[0];
  const selectedEvent = catalog.find(c => c.id === data.competition_id);
  const linkRequired = Boolean(campaign.config.artifact_required && selectedEvent && selectedEvent.data.event_type !== 'sport');
  useEffect(() => {
    const missingLink = linkRequired && artifacts.trim() && !artifactLinks(artifacts).length;
    linksField.current?.setCustomValidity(missingLink ? 'Добавьте полную ссылку, которая начинается с https:// или http://.' : '');
  }, [artifacts, linkRequired]);
  return <div className="ac-form-page ac-application">
    <header className="ac-application-header">
      <button type="button" className="ac-text-button" disabled={action.busy} onClick={onCancel}>← К достижениям</button>
      <h1>{item ? 'Дополнить достижение' : 'Новое достижение'}</h1>
      <p>{campaign.title} · Срок подачи — 7 дней после мероприятия. Поздние заявки тоже рассмотрят.</p>
    </header>
    <form className="ac-form ac-application-form" onSubmit={e => {
      e.preventDefault();
      if (action.busy || uploadLock.current || pendingFiles.length) return;
      if (!data.file_ids.length) {
        setFileError(participation ? 'Приложите именное подтверждение участия.' : 'Приложите диплом или другое подтверждение победы.');
        fileInput.current?.focus();
        return;
      }
      void action.run(async () => {
        const saved = await save(true);
        if (getSessionToken()) {
          void communityApi.track('perezachet_submitted', 'academic_credit', saved.id);
          void communityApi.track('academic_credit_submitted', 'academic_credit', saved.id, {
            properties: { target_type: currentData.current.achievement_type || 'victory' }
          }).catch(() => undefined);
        }
        onDone(saved.id);
      });
    }}>
      <section className="ac-card ac-form-section">
        <h2>Соревнование и результат</h2>
        <fieldset className="ac-kind-field" disabled={action.busy}>
          <legend>Что подаёте</legend>
          <div className="ac-kind-options">
            <label><input type="radio" name="achievement_type" value="victory" checked={!participation} onChange={() => selectAchievementType('victory')} /><span>Победа или призовое место</span></label>
            <label><input type="radio" name="achievement_type" value="participation" checked={participation} onChange={() => selectAchievementType('participation')} /><span>Участие в спортивном программировании <small>Для учёта активности в ACM MISIS</small></span></label>
          </div>
        </fieldset>
        <CatalogPicker campaign={campaign.id} kind="competition" sportOnly={participation} items={choices}
          value={data.competition_id || ''} loaded={competitions.loaded} error={competitions.error} busy={action.busy}
          initialHeldOn={data.won_on || ''} dateMin={campaign.config.starts_on} dateMax={dateMax}
          onRetry={competitions.refresh} onSelect={id => selectCompetition(choices.find(c => c.id === id))}
          onSaved={event => { selectCompetition(event); competitions.refresh(event); }} />
        <Field label="Дата мероприятия" hint="Для многодневного мероприятия укажите день подведения итогов."><DateInput required min={campaign.config.starts_on} max={dateMax} value={data.won_on || ''} onChange={value => change('won_on', value || null)} /></Field>
        <Field label="Место / результат" counter={{ value: data.result, max: achievementLimits.result }}><input required value={data.result} onChange={e => change('result', e.target.value)} placeholder={participation ? "Например, 65-е место из 300, решено 5 задач" : "Например, 1-е место в треке…"} /></Field>
        <Field label={participation ? "Комментарий к участию (необязательно)" : "Расскажите о достижении"} counter={{ value: data.description, max: achievementLimits.description }}><textarea required={!participation} rows={participation ? 3 : 6} value={data.description} onChange={e => change('description', e.target.value)} /></Field>
        <Field label={participation ? 'Ваша роль в команде (необязательно)' : 'Ваша роль и личный вклад'} counter={{ value: data.role, max: achievementLimits.role }}><textarea required={!participation} value={data.role} onChange={e => change('role', e.target.value)} /></Field>
        <div className="ac-columns"><Field label="Команда (необязательно)" counter={{ value: data.team, max: achievementLimits.team }}><input value={data.team} onChange={e => change('team', e.target.value)} /></Field><Field label="Трек или номинация (необязательно)" counter={{ value: data.track, max: achievementLimits.track }}><input value={data.track} onChange={e => change('track', e.target.value)} /></Field></div>
      </section>
      <section className="ac-card ac-form-section">
        <h2>Данные студента</h2>
        <div className="ac-columns">
          <Field label="ФИО полностью"><input required minLength={3} maxLength={achievementLimits.name} value={data.name} onChange={e => change('name', e.target.value)} autoComplete="name" /></Field>
          <Field label="Учебная группа"><input required minLength={2} maxLength={achievementLimits.educational_group} value={data.educational_group} onChange={e => change('educational_group', e.target.value)} /></Field>
        </div>
        <Field label="Электронная почта (необязательно)"><input type="email" maxLength={achievementLimits.email} value={data.email} onChange={e => change('email', e.target.value)} autoComplete="email" /></Field>
        <small>Контакт в Telegram из вашего профиля — {bootstrap.telegram_username ? '@' + bootstrap.telegram_username : bootstrap.user_id}.</small>
      </section>
      <section className="ac-card ac-form-section">
        <h2>Подтверждение результата</h2>
        <p>{participation ? 'Приложите сертификат или другое именное подтверждение участия и результата. Подойдёт скриншот таблицы результатов с вашим именем.' : 'Приложите диплом или другое подтверждение победы.'}</p>
        <small id="ac-file-limits">До 20 файлов в PDF, JPEG, PNG или WebP. Размер файла — до 20 МБ, изображения — до 40 мегапикселей.</small>
        <div className="ac-columns">
          <Field label="Категория новых файлов"><select disabled={action.busy} value={category} onChange={e => setCategory(e.target.value)}>
            {Object.entries(materialCategories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></Field>
          <Field label="Добавить файлы"><input ref={fileInput} type="file" multiple accept="application/pdf,image/jpeg,image/png,image/webp,.pdf,.png,.jpg,.jpeg,.webp"
            aria-describedby={fileError ? 'ac-file-limits ac-file-error' : 'ac-file-limits'}
            disabled={action.busy || attachmentCount(data.file_ids, selectedFiles) >= maxMaterials} onChange={chooseFiles} /></Field>
        </div>
        {listError && <Notice error>{listError}</Notice>}
        {fileError && <div id="ac-file-error"><Notice error>{fileError}</Notice></div>}
        <div aria-live="polite">{pendingFiles.map(entry => <div className="ac-upload-row" key={entry.key}>
          <strong>{entry.file.name}</strong><span>{entry.status === 'error' ? entry.error : entry.status === 'saving' ? 'Сохраняем в черновике…' : entry.status === 'uploading' ? 'Загружаем…' : 'Файл выбран. Ожидает загрузки…'}</span>
          {entry.status === 'error' && <div className="ac-actions"><button disabled={action.busy} type="button" className="ac-secondary" onClick={() => loadFiles([entry])}>Повторить загрузку</button><button disabled={action.busy} type="button" className="ac-text-button" onClick={() => setSelectedFiles(values => values.filter(value => value.key !== entry.key))}>Убрать из загрузки</button></div>}
        </div>)}</div>
        <small>{attachmentCount(data.file_ids, selectedFiles)} / {maxMaterials} файлов выбрано. Категорию каждого файла можно изменить ниже и сохранить вместе с заявкой.</small>
        {materials.filter(f => data.file_ids.includes(f.id)).map(f => <div className="ac-file-row" key={f.id}><span>{f.name}<small className="ac-file-saved">Прикреплён к заявке</small></span><select aria-label={'Категория файла ' + f.name} value={materialCategory(data, f)} disabled={action.busy} onChange={e => replaceData(changeMaterialCategory(currentData.current, f.id, e.target.value))}>{Object.entries(materialCategories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>{isEvidence(materialCategory(data, f)) && <label className="ac-check"><input type="radio" disabled={action.busy} name="primary" checked={data.primary_file_id === f.id} onChange={() => change('primary_file_id', f.id)} />Основное подтверждение</label>}<button disabled={action.busy} type="button" className="ac-text-button" onClick={() => replaceData(removeMaterial(currentData.current, f.id))}>Убрать</button></div>)}
        <Field label={participation ? 'Ссылки на результаты (необязательно)' : linkRequired ? 'Ссылка на решение' : 'Ссылки и пояснения к решению (необязательно)'}
          counter={{ value: artifacts, max: achievementLimits.artifact_text }}
          hint={participation ? 'Можно указать таблицу результатов или профиль участника.' : linkRequired ? 'Укажите полную ссылку на репозиторий, демо или прототип. Можно добавить до 15 ссылок и пояснения.' : 'Можно добавить до 15 ссылок и пояснение, например «решение под NDA».'}>
          <textarea ref={linksField} required={linkRequired} value={artifacts} onChange={e => { artifactInput.current = e.target.value; setArtifacts(e.target.value); }} />
        </Field>
      </section>
      <section className="ac-card ac-form-section">
        <h2>Отправка заявки</h2>
        <details className="ac-disclosure"><summary>Правила семестра и ограничения</summary><Rules campaign={campaign} /></details>
        <label className="ac-check"><input type="checkbox" checked={accepted} onChange={e => setAccepted(e.target.checked)} required />Я прочитал(а) правила семестра и предупреждение об ограничениях отдельных предметов и преподавателей.</label>
        {pendingFiles.some(file => file.status === 'error') && <Notice error>Чтобы отправить заявку, повторите загрузку файлов с ошибкой или уберите их из списка. Если выбрали новую копию, уберите старую.</Notice>}
        {action.feedback}
        <div className="ac-actions"><button disabled={action.busy || !!pendingFiles.length}>Отправить комиссии</button><button disabled={action.busy} type="button" className="ac-secondary" onClick={() => void action.run(saveDraft, 'Черновик сохранён')}>Сохранить черновик</button></div>
      </section>
    </form>
  </div>;
}

export function SubjectForm({ campaign, parent, item, imported = false, trial = false, usedKeys = [], onDone, onCancel }: { campaign: Campaign; parent: RecordItem; item?: RecordItem; imported?: boolean; trial?: boolean; usedKeys?: string[]; onDone: (id: string) => void; onCancel: () => void }) {
  const courses = useCatalog(campaign.id, 'course'), action = useAction();
  const [courseId, setCourseId] = useState(item?.data.course_id || parent.data.proposed_course_id || ''), [accepted, setAccepted] = useState(false), [evidence, setEvidence] = useState(item?.data.evidence || '');
  const [id] = useState(item?.id || crypto.randomUUID());
  const [privateCourses, setPrivateCourses] = useState<Catalog[]>([]);
  const allCourses = [...courses.items, ...privateCourses];
  const available = allCourses.filter(c => (!c.data.groups.length || c.data.groups.includes(parent.educational_group)) && !usedKeys.includes(courseKey(c.data.name)));
  const course = available.find(c => c.id === courseId);
  function selectCourse(id: string) {
    setCourseId(id);
    setAccepted(false);
  }
  return <div className="ac-form-page ac-application"><header className="ac-application-header"><button className="ac-text-button" onClick={onCancel}>← Назад</button><h1>{subjectBasisLabel(parent.data, parent.source)}</h1><p>{parent.name} · {isAcmParticipation(parent) ? 'Один общий предмет за два участия' : parent.data.competition?.name}</p></header>
    <form className="ac-card ac-form" onSubmit={e => {
      e.preventDefault();
      if (!course) return;
      void action.run(async () => {
        const saved = await api<RecordItem>(trial ? '/selection/trial/subjects' : '/subjects?imported=' + imported, {
          id, parent_id: parent.id, version: item?.version || 0, course_id: course.id, course_version: course.version,
          accepted_rules_version: campaign.rules_version, accepted_conditions: accepted, evidence,
          ...(trial && privateCourses.some(c => c.id === course.id) ? { proposed_course: course.data } : {}),
        });
        if (getSessionToken() && !imported) {
          if (!trial && saved.status === 'review') {
            void communityApi.track('perezachet_subject_submitted', 'academic_credit', saved.id);
          }
          void communityApi.track('academic_credit_selection_submitted', 'academic_credit', saved.id, {
            properties: { target_type: trial ? 'trial' : 'subject' },
          }).catch(() => undefined);
        }
        onDone(saved.id);
      });
    }}>
      {isAcmParticipation(parent) && <Notice>Повторять выбор во второй заявке не нужно. Комиссия проверит участия и условия перезачёта</Notice>}
      {parent.status === 'review' && <Notice>Предмет и достижение рассматриваются отдельно. Выполнение условий проверим перед итоговым списком</Notice>}
      <CatalogPicker campaign={campaign.id} kind="course" items={available} value={course?.id || ''} loaded={courses.loaded}
        error={courses.error} busy={action.busy} onRetry={courses.refresh} onSelect={selectCourse}
        createEntry={trial ? async data => {
          if (usedKeys.includes(courseKey(data.name))) throw new Error('Этот предмет уже выбран по другому достижению.');
          const existing = allCourses.find(c => courseKey(c.data.name) === courseKey(data.name) && courseKey(c.data.teacher) === courseKey(data.teacher));
          if (existing) return existing;
          const saved: Catalog = { id: crypto.randomUUID(), campaign_id: campaign.id, kind: 'course', version: 1, verified: false, data };
          setPrivateCourses(values => [...values, saved]);
          return saved;
        } : undefined}
        onSaved={saved => {
          if (saved.data.groups.length && !saved.data.groups.includes(parent.educational_group)) {
            throw new Error('Такой предмет уже есть в списке и доступен другим группам. Выберите другой предмет или уточните условия у комиссии.');
          }
          if (usedKeys.includes(courseKey(saved.data.name))) throw new Error('Этот предмет уже выбран по другому достижению.');
          if (!trial) courses.refresh(saved);
          selectCourse(saved.id);
        }} />

      {!!usedKeys.length && <small>Предметы, уже выбранные по другим достижениям, скрыты из списка.</small>}
      {course && <section className="ac-course-summary"><h2>{course.data.name}</h2><p>{course.data.teacher}</p><strong>Результат: {course.data.benefit}</strong><p className="ac-prewrap">{course.data.conditions || 'Специальные условия пока не указаны.'}</p>{!course.verified && <Notice>Комиссия ещё проверяет этот вариант предмета. Если условия изменятся, потребуется повторное ознакомление.</Notice>}</section>}
      <Field label={imported ? 'Подтверждение ознакомления студента с правилами и условиями' : 'Подтверждение выполнения условий / пояснение'}><textarea required={imported} value={evidence} onChange={e => setEvidence(e.target.value)} /></Field>
      <details className="ac-disclosure"><summary>Правила семестра и ограничения</summary><Rules campaign={campaign} /></details>
      <label className="ac-check"><input type="checkbox" required checked={accepted} onChange={e => setAccepted(e.target.checked)} />{imported ? 'Ознакомление студента с правилами и условиями подтверждено.' : 'Я прочитал(а) правила и условия именно этого предмета у указанного преподавателя.'}</label>
      {action.feedback}<button disabled={action.busy || !accepted || !course}>Отправить предмет на согласование</button>
    </form>
  </div>;
}

export function RecordList({ records, onOpen }: { records: RecordItem[]; onOpen: (id: string) => void }) {
  if (!records.length) return <Notice>Здесь пока нет записей.</Notice>;
  return <div className="ac-record-list">{records.map(r => <button className="ac-record-card" key={r.id} onClick={() => onOpen(r.id)}><div><p className="ac-eyebrow">{r.kind === 'subject' ? 'Предмет' : 'Достижение'} · {r.campaign_title}</p><strong>{r.kind === 'subject' ? r.data.course?.name : r.data.competition?.name || 'Черновик достижения'}</strong><p>{r.name} · {r.educational_group}</p><small>{r.kind === 'subject' ? r.data.course?.teacher : `${achievementLabel(r.data, r.source)} · ${r.data.result}`} · {dateLabel(r.submitted_at)}</small>{'ai_recommendation' in r && r.kind === 'achievement' && <p className="ac-ai-list-summary"><strong>Рекомендация от ИИ:</strong> {r.ai_recommendation?.conclusion || 'Ещё не проверено'}</p>}</div><Status value={r.status} /></button>)}</div>;
}

export default function StudentCredit({ onClose, startNew = false, trial = false }: { onClose: () => void; startNew?: boolean; trial?: boolean }) {
  const [boot, setBoot] = useState<Bootstrap>(), [records, setRecords] = useState<RecordItem[]>([]), [campaignId, setCampaignId] = useState(0), [generation, setGeneration] = useState(0), [error, setError] = useState('');
  const [selected, setSelected] = useState(() => { if (startNew || trial) return ''; const v = new URLSearchParams(location.search).get('credit'); return v && !['1', 'selection', 'trial'].includes(v) ? v : ''; });
  const [edit, setEdit] = useState<RecordItem | 'new' | undefined>(startNew ? 'new' : undefined), [subject, setSubject] = useState<{ parent: RecordItem; item?: RecordItem }>();
  const campaign = boot?.campaigns.find(c => c.id === campaignId);
  useEffect(() => {
    let active = true;
    setError('');
    (trial ? api<{ bootstrap: Bootstrap; records: RecordItem[] }>('/selection/trial').then(v => [v.bootstrap, v.records] as const) : Promise.all([api<Bootstrap>('/bootstrap'), api<RecordItem[]>('/records')])).then(([b, r]) => { if (active) { setBoot(b); setRecords(r); setCampaignId(old => old || b.campaigns[0]?.id || 0); setError(''); } }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [generation, trial]);
  function refresh() { setGeneration(n => n + 1); }
  function done(id: string) { setEdit(undefined); setSubject(undefined); setSelected(id); refresh(); }
  const selectedRecord = records.find(r => r.id === selected);
  const selectedCampaign = boot?.campaigns.find(c => c.id === selectedRecord?.campaign_id);
  const showingEdit = Boolean(boot && edit && campaign && (edit !== 'new' || campaign.config.accepting));
  const showingSubject = Boolean(boot && !showingEdit && subject);
  const showingSelected = Boolean(boot && !showingEdit && !showingSubject && selected);
  const inSubView = showingEdit || showingSubject || showingSelected;
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  useEffect(() => {
    return acquireTelegramBackButton(() => {
      if (showingEdit) setEdit(undefined);
      else if (showingSubject) setSubject(undefined);
      else if (showingSelected) setSelected('');
      else onCloseRef.current();
    });
  }, [showingEdit, showingSubject, showingSelected]);
  function chooseSubject(record: RecordItem) {
    const choice = subjectChoice(records, record);
    if (choice.conflict) { setCampaignId(record.campaign_id); setSelected(''); return; }
    if (choice.item && !['revision', 'draft'].includes(choice.item.status)) { setSelected(choice.item.id); return; }
    setSubject({ parent: choice.parent, item: choice.item }); setSelected('');
  }
  return <div className="ac-root ac-student">
    {!inSubView && (
      <div className="ac-toolbar">
        <button type="button" className="ac-secondary" onClick={onClose}>← В ITAM</button>
        {!error && <button type="button" className="ac-secondary" onClick={refresh}>Обновить</button>}
      </div>
    )}
    {trial && <Notice>🧪 Тест выбора предметов</Notice>}
    {error && (
      <Notice error>
        {error}
        <button type="button" className="ac-secondary" onClick={refresh}>Повторить</button>
      </Notice>
    )}
    {!boot && !error && <Notice>Загружаем достижения…</Notice>}
    {boot && (showingEdit && campaign ? <AchievementForm bootstrap={boot} campaign={campaign} item={edit === 'new' ? undefined : edit} onCancel={() => setEdit(undefined)} onDone={done} />
      : showingSubject && subject ? <SubjectForm campaign={boot.campaigns.find(c => c.id === subject.parent.campaign_id)!} parent={subject.parent} item={subject.item} trial={trial} usedKeys={usedCourseKeys(records.filter(r => r.campaign_id === subject.parent.campaign_id), subject.item?.id)} onDone={done} onCancel={() => setSubject(undefined)} />
      : trial && showingSelected ? selectedRecord ? <TrialRecord record={selectedRecord} onBack={() => setSelected('')} /> : <Notice>Загружаем тестовую заявку…</Notice>
      : showingSelected ? <Viewer key={selected} id={selected} onClose={() => setSelected('')} onChanged={refresh} onEdit={r => { setCampaignId(r.campaign_id); if (r.kind === 'achievement') setEdit(r); else { const parent = records.find(p => p.id === r.parent_id); if (parent) setSubject({ parent, item: r }); } setSelected(''); }} subjectActionLabel={selectedRecord && isAcmParticipation(selectedRecord) && subjectChoice(records, selectedRecord).item ? 'Открыть выбранный предмет ACM' : 'Выбрать предмет'} onSubject={selectionIsOpen(selectedCampaign) ? chooseSubject : undefined} />
      : <><div className="ac-title-row"><div><p className="ac-eyebrow">ITAM · Студентам</p><h1>Мои достижения</h1></div>{!trial && campaign?.config.accepting && <button className="ac-submit-achievement" onClick={() => setEdit('new')}>Подать достижение</button>}</div>
        {boot.campaigns.length ? <><Field label="Семестр"><select value={campaignId} onChange={e => setCampaignId(Number(e.target.value))}>{boot.campaigns.map(c => <option value={c.id} key={c.id}>{c.title}</option>)}</select></Field>{campaign && <>{!campaign.config.accepting && <Notice>Приём достижений за этот семестр закрыт.</Notice>}<Notice>{selectionIsOpen(campaign) ? `Выбор предметов открыт.${campaign.closes_at ? ' Подать выбор нужно до ' + dateLabel(campaign.closes_at) + ' (Москва).' : ''}` : campaign.opens_at ? `Выбор предметов откроется ${dateLabel(campaign.opens_at)} (Москва).` : 'Комиссия сообщит, когда откроется выбор предметов.'}</Notice><details className="ac-card"><summary>Правила и ограничения</summary><Rules campaign={campaign} /></details></>}{campaign && <SelectionDashboard campaign={campaign} records={records.filter(r => r.campaign_id === campaignId)} onChoose={chooseSubject} onOpen={setSelected} />}</> : <Notice>Администратор ещё не открыл семестр.</Notice>}
      </>)}
  </div>;
}
