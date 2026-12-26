import type { Campaign, RecordItem } from './api';
import { dateLabel } from './api';
import { Notice, Status } from './shared';
import { canSelectBasis, selectionIsOpen, selectionGroups } from './selectionState';
import { achievementLabel, subjectBasisLabel } from './achievement';

export function SelectionDashboard({ campaign, records, onChoose, onOpen }: { campaign: Campaign; records: RecordItem[]; onChoose: (record: RecordItem) => void; onOpen: (id: string) => void }) {
  const groups = selectionGroups(records), open = selectionIsOpen(campaign);
  const available = groups.filter(g => g.parents.some(r => canSelectBasis(r, campaign)) && !g.children.length).length;
  const pending = groups.flatMap(g => g.children).filter(r => r.status === 'review').length;
  return <section className="ac-selection-dashboard" aria-label="Предметы по достижениям">
    <div className="ac-selection-counts"><span>Можно выбрать: <strong>{open ? available : 0}</strong></span><span>Ожидают комиссию: <strong>{pending}</strong></span></div>
    <p>За два участия в ACM MISIS — один общий предмет. За каждую победу или призовое место — отдельный предмет</p>
    {!groups.length && <Notice>Здесь появятся ваши достижения и выбранные по ним предметы.</Notice>}
    {groups.map(group => {
      const { parents, children, acm } = group;
      const parent = parents.find(r => canSelectBasis(r, campaign)) || parents[0];
      const history = records.filter(r => r.kind === 'subject' && parents.some(p => p.id === r.parent_id) && ['rejected', 'cancelled'].includes(r.status));
      const courseChoice = children.length ? children.map(child => <div className="ac-selection-course" key={child.id}>
        <p className="ac-eyebrow">{subjectBasisLabel(parent.data, parent.source)}</p><h3>{child.data.course?.name}</h3><p>{child.data.course?.teacher}</p>
        {acm ? <div className="ac-acm-course-footer"><div><strong>{child.data.course?.benefit}</strong>{child.status === 'review' ? <span className="ac-status ac-status--review">Ожидает решения комиссии</span> : <Status value={child.status} />}</div>
          <div className="ac-actions"><button className="ac-secondary" onClick={() => onOpen(child.id)}>Открыть предмет</button>{['revision', 'draft'].includes(child.status) && open && children.length === 1 && <button onClick={() => onChoose(parent)}>Исправить выбор</button>}</div>
        </div> : <><strong>{child.data.course?.benefit}</strong>{child.status === 'review' ? <Notice>Ожидает решения комиссии</Notice> : <Status value={child.status} />}
          <div className="ac-actions"><button className="ac-secondary" onClick={() => onOpen(child.id)}>Открыть заявку на предмет</button>{['revision', 'draft'].includes(child.status) && open && children.length === 1 && <button onClick={() => onChoose(parent)}>Исправить выбор</button>}</div>
        </>}
      </div>) : canSelectBasis(parent, campaign) ? open ? <button onClick={() => onChoose(parent)}>Выбрать предмет</button> : <Notice>Выбор предметов {campaign.closes_at && new Date(campaign.closes_at).getTime() <= Date.now() ? 'закрыт' : 'пока не открыт'}.</Notice> : <Notice>{parent.status === 'draft' ? 'Черновик ещё не отправлен комиссии.' : parent.status === 'review' ? 'Достижение ещё проверяется.' : 'Откройте достижение, чтобы посмотреть решение комиссии.'}</Notice>;
      return <article className={'ac-card ac-selection-card' + (acm ? ' ac-selection-card--acm' : '')} key={group.id}>
        {acm ? <div className="ac-acm-heading"><h2>Активность ACM MISIS</h2><p>Один общий предмет за два участия</p></div> : <div className="ac-title-row"><div><p className="ac-eyebrow">{achievementLabel(parent.data, parent.source)}</p><h2>{parent.data.competition?.name || parent.data.source_list || 'Черновик достижения'}</h2><p>{parent.data.result}</p></div><Status value={parent.status} /></div>}
        {children.length > 1 && <Notice error>Для ACM уже выбрано несколько предметов. Для перезачёта можно оставить один. Напишите Даниилу @Daniil_Y, какой предмет оставить.</Notice>}
        {acm ? <div className="ac-acm-content">
          <ul className="ac-acm-participations">{parents.map(r => <li key={r.id}><div><button className="ac-text-button" onClick={() => onOpen(r.id)}>{r.data.competition?.name || 'Черновик участия'}</button><p>{r.data.result}</p></div><Status value={r.status} /></li>)}</ul>
          <div className="ac-acm-choice">{courseChoice}</div>
        </div> : courseChoice}
        {!!history.length && <details><summary>Предыдущие решения по выбору предмета</summary>{history.map(r => <button className="ac-secondary" key={r.id} onClick={() => onOpen(r.id)}>{r.data.course?.name} · {r.data.course?.teacher} · {r.status === 'rejected' ? 'Отклонено — посмотреть причину' : 'Отменено'}</button>)}</details>}
        {!acm && <button className="ac-text-button" onClick={() => onOpen(parent.id)}>Посмотреть достижение →</button>}
      </article>;
    })}
  </section>;
}

export function TrialRecord({ record, onBack }: { record: RecordItem; onBack: () => void }) {
  return <section className="ac-card ac-form"><button className="ac-secondary" onClick={onBack}>← К моим достижениям</button><p className="ac-eyebrow">Личный тест · {record.campaign_title}</p><h1>{record.kind === 'subject' ? record.data.course?.name : record.data.competition?.name}</h1>
    {record.kind === 'subject' ? <><p>Преподаватель: {record.data.course?.teacher}</p><strong>Результат: {record.data.course?.benefit}</strong><Notice>Ожидает решения комиссии</Notice><p>{record.data.course?.conditions}</p><p>{record.data.evidence}</p><small>Отправлено: {dateLabel(record.submitted_at)}</small><button onClick={onBack}>К выбору следующего достижения</button></> : <><Status value={record.status} /><p>{record.data.description}</p></>}
  </section>;
}
