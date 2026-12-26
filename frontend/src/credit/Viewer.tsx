import { achievementLabel, isParticipation, subjectBasisLabel } from './achievement';
import { useEffect, useRef, useState } from 'react';
import { api, blob, dateLabel, download, type Detail, type Material } from './api';
import { Field, Notice, Status, useAction } from './shared';
import { MarkdownContent } from '../MarkdownContent';
import { isEvidence, materialCategories } from './materials';
import { canQuickApprove, canReviewCurrent } from './reviewQueue';

function Diploma({ files, primary }: { files: Material[]; primary?: string | null }) {
  const [selected, setSelected] = useState(primary || files.find(f => isEvidence(f.category))?.id || files[0]?.id || '');
  const [url, setUrl] = useState(''), [error, setError] = useState(''), [scale, setScale] = useState(1), [angle, setAngle] = useState(0);
  const frame = useRef<HTMLDivElement>(null);
  const file = files.find(f => f.id === selected) || files[0];
  useEffect(() => {
    if (!file) return;
    let active = true, objectUrl = '';
    setUrl(''); setError(''); setScale(1); setAngle(0);
    blob('/files/' + file.id).then(value => {
      objectUrl = URL.createObjectURL(value);
      if (active) setUrl(objectUrl); else URL.revokeObjectURL(objectUrl);
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [file?.id]);
  if (!file) return <div className="ac-material-empty"><span>▧</span><h3>Материалов для просмотра нет</h3><p>У записей из списков основанием служит утверждённый список. Доступ к оригиналам также может быть ограничен вашей ролью.</p></div>;
  return <div className="ac-diploma" ref={frame}>
    <div className="ac-diploma-tools">
      <select aria-label="Материал" value={file.id} onChange={e => setSelected(e.target.value)}>{files.map(f => <option value={f.id} key={f.id}>{materialCategories[f.category as keyof typeof materialCategories] || f.category} · {f.name}</option>)}</select>
      <div className="ac-actions">
        {file.content_type !== 'application/pdf' && <><button className="ac-secondary" onClick={() => setScale(s => Math.min(3, s + .25))} aria-label="Увеличить">+</button><button className="ac-secondary" onClick={() => setScale(s => Math.max(.5, s - .25))} aria-label="Уменьшить">−</button><button className="ac-secondary" onClick={() => setAngle(a => a + 90)} aria-label="Повернуть">↻</button></>}
        <button className="ac-secondary" onClick={() => void frame.current?.requestFullscreen?.().catch(() => setError('Откройте оригинал отдельной вкладкой.'))}>На весь экран</button>
        {url && <a className="ac-button ac-secondary" href={url} target="_blank" rel="noreferrer">Оригинал ↗</a>}
        {url && <a className="ac-button ac-secondary" href={url} download={file.name}>Скачать</a>}
      </div>
    </div>
    {error && <Notice error>{error}</Notice>}
    <div className="ac-document-stage">
      {!url && !error && <p role="status">Загружаем материал…</p>}
      {url && (file.content_type === 'application/pdf' ? <iframe title={file.name} src={url + '#toolbar=1&navpanes=1'} /> : <img alt={file.name} src={url} style={{ transform: `rotate(${angle}deg) scale(${scale})` }} />)}
    </div>
    {file.content_type === 'application/pdf' && <small>Листайте страницы и меняйте масштаб в панели PDF. На телефоне можно открыть «Оригинал».</small>}
  </div>;
}

export function Viewer({ id, staff = false, admin = false, readOnly = false, reviewerId, position, onClose, onProfile, onEdit, onSubject, subjectActionLabel = 'Выбрать предмет', onAcmCheck, onChanged, previous, next }: {
  id: string; staff?: boolean; admin?: boolean; readOnly?: boolean; onClose: () => void; onProfile?: (id: string) => void;
  reviewerId?: number; position?: { index: number; total: number };
  onEdit?: (record: Detail) => void; onSubject?: (record: Detail) => void; onChanged: () => void; subjectActionLabel?: string; onAcmCheck?: () => void;
  previous?: () => void; next?: () => void;
}) {
  const [record, setRecord] = useState<Detail>(), [error, setError] = useState(''), [version, setVersion] = useState<number>(), [generation, setGeneration] = useState(0);
  const [decision, setDecision] = useState('approve'), [reason, setReason] = useState(''), [changes, setChanges] = useState(''), [evidence, setEvidence] = useState('');
  const [approvedVersion, setApprovedVersion] = useState<number>();
  const [rejectOpen, setRejectOpen] = useState(false), [rejectReason, setRejectReason] = useState(''), [rejectVersion, setRejectVersion] = useState<number>();
  const writing = useRef(false);
  const action = useAction();
  const compact = staff;
  useEffect(() => {
    let active = true;
    setError('');
    api<Detail>(`/records/${id}?staff=${staff}${version ? '&version=' + version : ''}`).then(r => { if (active) setRecord(r); }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [id, staff, version, generation]);
  function refresh() { setGeneration(n => n + 1); onChanged(); }
  async function saveReview(value: string, overrideReason?: string) {
    if (!record || writing.current) return;
    writing.current = true;
    try {
      await action.run(async () => {
        const saved = await api<Pick<Detail, 'status'>>(`/records/${id}/review`, { version: overrideReason !== undefined ? rejectVersion : record.version, decision: value, reason: value === 'approve' ? '' : overrideReason ?? reason, changes: value === 'approve' || overrideReason !== undefined ? '' : changes });
        setApprovedVersion(value === 'approve' ? record.version : undefined);
        setRecord(r => r ? { ...r, status: saved.status, can_review: r.can_review && saved.status === 'review', can_preapprove: r.can_preapprove && saved.status === 'review', reviews: r.reviews.map(v => v.reviewer_id === reviewerId ? { ...v, decision: value, reason: value === 'approve' ? '' : overrideReason ?? reason, changes: value === 'approve' || overrideReason !== undefined ? '' : changes } : v) } : r);
        if (value === 'reject') setRejectOpen(false);
        refresh();
      }, value === 'approve' ? 'Ваше подтверждение сохранено' : value === 'reject' ? 'Отклонение сохранено. Сообщение в Telegram не отправлено.' : 'Решение сохранено');
    } finally { writing.current = false; }
  }
  const current = !readOnly && record && record.version === record.current_version;
  const d = record?.data;
  const telegramUsername = d?.telegram_username?.replace(/^@+/, '').trim();
  const telegramUrl = telegramUsername ? 'https://t.me/' + encodeURIComponent(telegramUsername) : record?.user_id ? 'tg://user?id=' + record.user_id : ''; 
  const ownApproved = !!record && (approvedVersion === record.version || record.reviews.some(r => r.reviewer_id === reviewerId && r.decision === 'approve'));
  const rejectStale = !canReviewCurrent(record, readOnly) || rejectVersion !== record?.version;
  return <section className={'ac-viewer' + (compact ? ' ac-viewer--review' : '')} aria-busy={action.busy}>
    <div className="ac-toolbar ac-viewer-navigation"><button className="ac-secondary" disabled={action.busy} onClick={onClose}>← К списку</button>{compact ? <><span>{position ? `Заявка ${position.index + 1} из ${position.total}` : readOnly ? 'Просмотр достижения' : 'Проверка заявки'}</span><button className="ac-text-button" disabled={action.busy} onClick={refresh}>Обновить</button></> : <div className="ac-actions"><button className="ac-secondary" onClick={previous} disabled={!previous || action.busy}>← Предыдущее</button><button className="ac-secondary" onClick={next} disabled={!next || action.busy}>Следующее →</button></div>}</div>
    {error && <Notice error>{error}</Notice>}{!record && !error && <Notice>Загружаем достижение…</Notice>}
    {record && d && <>
      <div className="ac-title-row ac-viewer-title"><div><p className="ac-eyebrow">{record.kind === 'subject' ? 'Согласование предмета' : 'Достижение'} · {record.campaign_title || (record.source === 'student' ? 'Заявка студента' : 'Утверждённый список')}</p><h1 title={d.competition?.name || d.source_list}>{d.competition?.name || d.source_list || 'Достижение'}</h1><div className="ac-viewer-student"><button className="ac-text-button" disabled={!onProfile || action.busy} onClick={() => onProfile?.(record.student_id)}>{record.private_fio || d.name || record.name} · {d.educational_group || record.educational_group}</button><span className="ac-viewer-contact-separator" aria-hidden="true">·</span>{telegramUrl ? <a className="ac-viewer-telegram" href={telegramUrl} target="_blank" rel="noreferrer" aria-label={'Telegram студента' + (telegramUsername ? ' @' + telegramUsername : '')}>{telegramUsername ? '@' + telegramUsername : 'Telegram'} ↗</a> : <span className="ac-viewer-no-telegram">Telegram не привязан</span>}</div></div><Status value={record.status} /></div>
      <div className="ac-toolbar ac-viewer-meta"><span>Отправлено: {dateLabel(record.submitted_at)}</span><label>Версия <select disabled={action.busy} value={record.version} onChange={e => { setRejectOpen(false); setRejectReason(''); setRecord(undefined); setVersion(Number(e.target.value)); }}>{record.versions.map(v => <option key={v.version} value={v.version}>{v.version} · {dateLabel(v.created_at)}{v.version === record.current_version ? ' · текущая' : ''}</option>)}</select></label></div>
      {readOnly ? <Notice>Только просмотр. Решения и данные заявки здесь не изменяются.</Notice> : !current && <Notice>Вы просматриваете сохранённую версию. Решения доступны для текущей версии.</Notice>}
      <div className="ac-review-layout">
        <Diploma key={record.id + ':' + record.version} files={record.files} primary={d.primary_file_id} />
        <div className="ac-information">
          {staff && record.kind === 'achievement' && <section className={'ac-ai-recommendation ac-ai-recommendation--' + (record.ai_recommendation?.verdict || 'unchecked')} aria-label="Рекомендация от ИИ">
            <h3>Рекомендация от ИИ</h3>
            <p>{record.ai_recommendation?.conclusion || 'Эта версия заявки ещё не проверена.'}</p>
            {record.ai_recommendation && <details><summary>Основание проверки · {dateLabel(record.ai_recommendation.checked_at)}</summary><ul>{record.ai_recommendation.details.checks.map((text, i) => <li key={i}>{text}</li>)}</ul>{record.ai_recommendation.details.evidence?.map((e, i) => <p key={i}><strong>{e.filename}, стр. {e.page}</strong><br />{e.text}</p>)}<small>Сверены ФИО в заявке и материалах, а для решения с хакатона — ссылка на GitHub. Подлинность документов и право на перезачёт оценивает комиссия.</small></details>}
          </section>}
          {staff && record.acm_approval?.blocked && <Notice>{record.acm_approval.message}{onAcmCheck && <button className="ac-secondary" onClick={onAcmCheck}>Открыть проверку ACM</button>}</Notice>}
          {record.kind === 'subject' && record.basis_pending && record.status !== 'cancelled' && <Notice>Предмет можно подтвердить сейчас. Достижение и выполнение условий проверим перед включением в итоговый список</Notice>}
          {record.kind === 'subject' && record.status === 'cancelled' && record.achievement?.status !== 'approved' && <Notice>Выбор предмета отменен. Причина — в решении по достижению</Notice>}
          {!!d.late_days && <Notice>Подано с просрочкой {d.late_days} дн. Рассматривается на общих основаниях.</Notice>}
          {d.course && <section className="ac-card ac-course-summary"><p className="ac-eyebrow">{subjectBasisLabel(d, record.source)}</p><h2>{d.course.name}</h2><p>{d.course.teacher}</p><strong>{d.course.benefit}</strong>{d.course.restricted && <><p className="ac-prewrap">{d.course.conditions}</p><Notice>{record.check ? `Условия проверены: ${record.check.evidence}` : 'Выполнение условий ещё не подтверждено'}</Notice></>}{d.evidence && <p className="ac-prewrap">Пояснение студента: {d.evidence}</p>}</section>}
          <dl className="ac-facts"><dt>Основание</dt><dd>{achievementLabel(d, record.source)}</dd><dt>Дата мероприятия</dt><dd>{dateLabel(d.won_on || d.competition?.held_on)}</dd><dt>Результат</dt><dd>{d.result || '—'}</dd><dt>Личная роль</dt><dd>{d.role || '—'}</dd><dt>Участники</dt><dd>{d.competition?.participants || '—'}</dd><dt>Призовой фонд</dt><dd>{d.competition?.prize_pool || '—'}</dd></dl>
          <section><h3>{isParticipation(d) ? 'Комментарий к участию' : 'О достижении'}</h3><p className="ac-prewrap">{d.description || (isParticipation(d) ? 'Без комментария.' : 'Основание подтверждено списком.')}</p></section>
          {d.artifact_text && d.artifact_text !== d.artifacts?.join('\n') && <section><h3>Пояснение к решению</h3><p className="ac-prewrap">{d.artifact_text}</p></section>}
          {d.competition?.website && <a href={d.competition.website} target="_blank" rel="noreferrer">Сайт соревнования ↗</a>}
          {!!d.artifacts?.length && <section><h3>{isParticipation(d) ? 'Ссылки на результаты' : 'Артефакты'}</h3>{d.artifacts.map((link, i) => <a className="ac-link-line" href={link} target="_blank" rel="noreferrer" key={link}>{i + 1}. {link}</a>)}</section>}
          <details open={!compact}><summary>Команда, номинация и контакты</summary><dl className="ac-facts"><dt>Команда</dt><dd>{d.team || '—'}</dd><dt>Трек / номинация</dt><dd>{d.track || '—'}</dd><dt>Почта</dt><dd>{d.email || '—'}</dd><dt>Telegram</dt><dd>{d.telegram_username ? '@' + d.telegram_username : record.user_id ? 'ID ' + record.user_id : 'Не привязан'}</dd></dl></details>
          {d.source_list && <p>Основание: {d.source_list}, строка {d.source_row}.</p>}{admin && d.source_sha256 && <button className="ac-secondary" onClick={() => void action.run(() => download('/imports/source/' + d.source_sha256, 'Исходный список.xlsx'))}>Скачать исходный список</button>}
          <details><summary>Правила, с которыми ознакомился студент</summary><MarkdownContent>{d.rules_snapshot || 'Основание из окончательного списка. Ознакомление с условиями предмета фиксируется на втором этапе.'}</MarkdownContent></details>
          {!!record.reviews.length && <details open={!compact}><summary>Решения комиссии · {record.reviews.filter(r => r.decision === 'approve').length} / {record.reviews.length}</summary>{record.reviews.map(v => <div className="ac-vote" key={v.reviewer_id}><strong>{v.reviewer_name}</strong><Status value={v.decision} />{v.reason && <p className="ac-prewrap">Причина: {v.reason}</p>}{v.changes && <p className="ac-prewrap">Что исправить: {v.changes}</p>}</div>)}</details>}
          {current && record.can_review && <details className="ac-other-decision" open={!compact}><summary>Вернуть на доработку или отклонить</summary><form className="ac-card ac-form" onSubmit={e => { e.preventDefault(); void saveReview(compact && decision === 'approve' ? 'revision' : decision); }}>
            <h3>Ваше решение</h3>
            <Field label="Решение"><select disabled={action.busy} value={compact && decision === 'approve' ? 'revision' : decision} onChange={e => setDecision(e.target.value)}>{!compact && <option value="approve">Подтвердить</option>}<option value="revision">Вернуть на доработку / смену предмета</option><option value="reject">Отклонить окончательно</option></select></Field>
            {(compact || decision !== 'approve') && <><Field label="Причина"><textarea required value={reason} onChange={e => setReason(e.target.value)} /></Field><Field label="Что нужно изменить, чтобы заявку приняли"><textarea required={decision !== 'reject'} value={changes} onChange={e => setChanges(e.target.value)} /></Field></>}
            <button disabled={action.busy}>Сохранить решение</button>
            {record.can_preapprove && <button type="button" className="ac-secondary" disabled={action.busy} onClick={() => void action.run(async () => { await api(`/records/${id}/preliminary`, { version: record.version }); }, 'Предварительное уведомление поставлено в очередь')}>Сообщить о предварительном принятии</button>}
          </form></details>}
          {current && (record.can_check_conditions ?? record.can_review) && d.course?.restricted && <form className="ac-card ac-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { await api(`/records/${id}/check`, { version: record.version, evidence }); refresh(); }, 'Выполнение условий подтверждено'); }}><h3>Проверка условий</h3><Field label="Чем подтверждено выполнение условий" hint="Например: 65 баллов БРС, ведомость от 15 декабря."><textarea required minLength={3} value={evidence} onChange={e => setEvidence(e.target.value)} /></Field><button disabled={action.busy}>Условия выполнены</button></form>}
          {current && !staff && (record.status === 'draft' || record.status === 'revision') && <button onClick={() => onEdit?.(record)}>Исправить и отправить</button>}
          {current && !staff && d.achievement_type === 'participation' && <Notice>За два участия в ACM MISIS выбирается один общий предмет. Повторять выбор во второй заявке не нужно.</Notice>}
          {current && record.kind === 'achievement' && (record.can_select_subject ?? record.status === 'approved') && (!staff || record.source !== 'student') && onSubject && <button onClick={() => onSubject(record)}>{subjectActionLabel}</button>}
          {current && admin && record.status !== 'finalized' && <details><summary>Повторное рассмотрение</summary><form className="ac-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { await api(`/records/${id}/reopen`, { version: record.version, reason }); refresh(); }); }}><Field label="Причина возврата"><textarea required minLength={3} value={reason} onChange={e => setReason(e.target.value)} /></Field><button disabled={action.busy}>Вернуть студенту на исправление</button></form></details>}
          {!compact && action.feedback}
          {!!record.audit.length && <details><summary>История действий ({record.audit.length})</summary>{record.audit.map(a => <p key={a.id}>{dateLabel(a.created_at)} · {a.action}</p>)}</details>}
        </div>
      </div>
    </>}
    {compact && <footer className="ac-review-footer">
      {rejectOpen && !readOnly ? <form className="ac-reject-inline" onSubmit={e => { e.preventDefault(); if (!rejectStale && rejectReason.trim()) void saveReview('reject', rejectReason.trim()); }}>
        <div><Field label="Причина отклонения"><textarea autoFocus required maxLength={5000} rows={2} disabled={action.busy} value={rejectReason} onChange={e => setRejectReason(e.target.value)} placeholder="Почему заявка отклонена" /></Field><small>Причина сохранится в карточке. Сообщение в Telegram не отправится.</small></div>
        <div className="ac-actions"><button className="ac-secondary" type="button" disabled={action.busy} onClick={() => setRejectOpen(false)}>Отмена</button><button className="ac-danger" disabled={action.busy || rejectStale || !rejectReason.trim()}>{action.busy ? 'Сохраняем…' : 'Сохранить отклонение'}</button></div>
        {rejectStale && <div className="ac-review-feedback"><Notice error>Заявка изменилась. Закройте форму и проверьте актуальную версию.</Notice></div>}
        {(action.error || action.success) && <div className="ac-review-feedback">{action.feedback}</div>}
      </form> : <>
      <div className="ac-review-feedback">{action.feedback}{!action.error && !action.success && <small>{readOnly ? 'Только просмотр. Данные и решения не изменяются.' : ownApproved ? 'Ваш голос учтён.' : record?.kind === 'subject' && record.status === 'approved' ? 'Выбор предмета согласован. Условия проверим перед итоговым списком.' : current && record?.can_review ? (record.kind === 'subject' ? 'Подтверждаете выбор предмета. Условия проверим перед итоговым списком.' : 'Подтверждается только открытая заявка.') : record ? 'Для этой заявки подтверждение недоступно.' : 'Загружаем заявку…'}</small>}</div>
      <div className="ac-actions"><button className="ac-secondary" disabled={!previous || action.busy} onClick={previous}>← Назад</button>{!readOnly && <><button className="ac-danger" disabled={action.busy || !canReviewCurrent(record, readOnly)} onClick={() => { setRejectReason(''); setRejectVersion(record?.version); setRejectOpen(true); }}>Отклонить</button><button className="ac-quick-approve" disabled={action.busy || !canQuickApprove(record, readOnly, reviewerId, approvedVersion)} onClick={() => void saveReview('approve')}>{action.busy ? 'Сохраняем…' : ownApproved ? '✓ Подтверждено вами' : 'Подтвердить'}</button></>}<button className="ac-review-next" disabled={!next || action.busy} onClick={next}>Дальше →</button></div>
      </>}
    </footer>}
  </section>;
}
