import type { Campaign, RecordItem } from './api';
import { dateLabel } from './api';
import { Notice, Status } from './shared';
import { canSelectBasis, selectionIsOpen, selectionRows } from './selectionState';

export function SelectionDashboard({ campaign, records, onChoose, onOpen }: { campaign: Campaign; records: RecordItem[]; onChoose: (record: RecordItem) => void; onOpen: (id: string) => void }) {
  const rows = selectionRows(records), open = selectionIsOpen(campaign);
  const available = rows.filter(r => canSelectBasis(r.parent, campaign) && !r.child).length;
  const pending = rows.filter(r => r.child?.status === 'review').length;
  return <section className="ac-selection-dashboard" aria-label="Предметы по достижениям">
    <div className="ac-selection-counts"><span>Можно выбрать: <strong>{open ? available : 0}</strong></span><span>Ожидают комиссию: <strong>{pending}</strong></span></div>
    <p>По каждому достижению можно выбрать один предмет. Прибавки по одному предмету не суммируются</p>
    {!rows.length && <Notice>Здесь появятся ваши достижения и выбранные по ним предметы.</Notice>}
    {rows.map(({ parent, child }) => <article className="ac-card ac-selection-card" key={parent.id}>
      <div className="ac-title-row"><div><p className="ac-eyebrow">Достижение</p><h2>{parent.data.competition?.name || parent.data.source_list || 'Черновик достижения'}</h2><p>{parent.data.result}</p></div><Status value={parent.status} /></div>
      {child ? <div className="ac-selection-course"><p className="ac-eyebrow">Выбранный предмет</p><h3>{child.data.course?.name}</h3><p>{child.data.course?.teacher}</p><strong>{child.data.course?.benefit}</strong>
        {child.status === 'review' ? <Notice>Ожидает решения комиссии</Notice> : <Status value={child.status} />}
        <div className="ac-actions"><button className="ac-secondary" onClick={() => onOpen(child.id)}>Открыть заявку на предмет</button>{child.status === 'revision' && open && <button onClick={() => onChoose(parent)}>Исправить выбор</button>}</div>
      </div> : canSelectBasis(parent, campaign) ? open ? <button onClick={() => onChoose(parent)}>Выбрать предмет</button> : <Notice>Выбор предметов {campaign.closes_at && new Date(campaign.closes_at).getTime() <= Date.now() ? 'закрыт' : 'пока не открыт'}.</Notice> : <Notice>{parent.status === 'draft' ? 'Черновик ещё не отправлен комиссии.' : parent.status === 'review' ? 'Достижение еще проверяется' : 'Откройте достижение, чтобы посмотреть решение комиссии.'}</Notice>}
      {records.some(r => r.parent_id === parent.id && ['rejected', 'cancelled'].includes(r.status)) && <details><summary>Предыдущие решения по выбору предмета</summary>{records.filter(r => r.parent_id === parent.id && ['rejected', 'cancelled'].includes(r.status)).map(r => <button className="ac-secondary" key={r.id} onClick={() => onOpen(r.id)}>{r.data.course?.name} · {r.data.course?.teacher} · {r.status === 'rejected' ? 'Отклонено — посмотреть причину' : 'Отменено'}</button>)}</details>}
      <button className="ac-text-button" onClick={() => onOpen(parent.id)}>Посмотреть достижение →</button>
    </article>)}
  </section>;
}

export function TrialRecord({ record, onBack }: { record: RecordItem; onBack: () => void }) {
  return <section className="ac-card ac-form"><button className="ac-secondary" onClick={onBack}>← К моим достижениям</button><p className="ac-eyebrow">Личный тест · {record.campaign_title}</p><h1>{record.kind === 'subject' ? record.data.course?.name : record.data.competition?.name}</h1>
    {record.kind === 'subject' ? <><p>Преподаватель: {record.data.course?.teacher}</p><strong>Результат: {record.data.course?.benefit}</strong><Notice>Ожидает решения комиссии</Notice><p>{record.data.course?.conditions}</p><p>{record.data.evidence}</p><small>Отправлено: {dateLabel(record.submitted_at)}</small><button onClick={onBack}>К выбору следующего достижения</button></> : <><Status value={record.status} /><p>{record.data.description}</p></>}
  </section>;
}
