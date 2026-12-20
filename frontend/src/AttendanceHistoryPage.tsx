import { useEffect, useMemo, useState } from 'react';
import { api } from './api';
import type { MyActivity, EventSummary } from './types';
import { EmptyState, Icon, LoadingState } from './ui';
import { attendanceDate, attendanceTime, groupPersonalAttendance, type AttendanceLocation } from './personalAttendance';

export function AttendanceVisitList({ visits, course = false }: { visits: EventSummary[]; course?: boolean }) {
  return <ul className="personal-attendance-list">{visits.map(event => {
    const occurrence = event.next_occurrence!;
    return <li className="personal-attendance-visit" key={occurrence.id}><span className="personal-attendance-icon"><Icon name={course ? 'book' : 'calendar'} /></span><div>{course ? <strong><time dateTime={occurrence.starts_at}>{attendanceDate(occurrence.starts_at)}</time></strong> : <><strong>{event.title}</strong><time dateTime={occurrence.starts_at}>{attendanceDate(occurrence.starts_at)}</time></>}<small>{course ? `${attendanceTime(occurrence.starts_at)} · ${event.title}` : attendanceTime(occurrence.starts_at)}{occurrence.place_name ? ` · ${occurrence.place_name}` : ''}</small></div><span className="personal-attendance-confirmed" aria-label="Посещение подтверждено"><Icon name="check" size={17} /></span></li>;
  })}</ul>;
}

export function AttendanceHistoryContent({ activity, location, onNavigate }: { activity: MyActivity; location: AttendanceLocation; onNavigate: (location: AttendanceLocation) => void }) {
  const history = useMemo(() => groupPersonalAttendance(activity.attended), [activity.attended]);
  if (location.kind === 'events') return <><h1>Посещения мероприятий</h1><p className="personal-attendance-caption">Посещений: {history.events.length}</p>{history.events.length ? <AttendanceVisitList visits={history.events} /> : <EmptyState icon="calendar" title="Посещений пока нет" text="После отметки на мероприятии здесь появятся его название и дата." />}</>;
  if (location.kind === 'courses') return <><h1>Посещения курсов</h1><p className="personal-attendance-caption">Откройте курс, чтобы посмотреть даты своих посещений.</p>{history.courses.length ? <ul className="personal-attendance-list">{history.courses.map(course => <li key={course.id}><button className="personal-attendance-course" type="button" onClick={() => onNavigate({ kind: 'course', courseId: course.id })}><span className="personal-attendance-icon"><Icon name="book" /></span><span><strong>{course.title}</strong><small>Посещений: {course.visits.length}</small><small>Последнее: {attendanceDate(course.visits[0].next_occurrence!.starts_at)}</small></span><Icon name="chevron" size={18} /></button></li>)}</ul> : <EmptyState icon="book" title="Посещений курсов пока нет" text="Курс появится здесь после первого подтверждённого посещения занятия." />}</>;
  const course = history.courses.find(item => item.id === location.courseId);
  return <><h1>{course?.title || 'Посещения курса'}</h1><p className="personal-attendance-caption">{course ? `Посещений: ${course.visits.length}` : 'Подтверждённых посещений этого курса не найдено.'}</p>{course && <AttendanceVisitList visits={course.visits} course />}</>;
}

export default function PersonalAttendance({ location, onNavigate, onBack }: { location: AttendanceLocation; onNavigate: (location: AttendanceLocation) => void; onBack: () => void }) {
  const [activity, setActivity] = useState<MyActivity>(), [error, setError] = useState(''), [loading, setLoading] = useState(true), [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    const controller = new AbortController(), timeout = window.setTimeout(() => controller.abort(), 12000);
    setLoading(true); setError('');
    void api.activity(controller.signal).then(value => { if (active) setActivity(value); }).catch(() => { if (active) setError('Не удалось загрузить посещения. Попробуйте ещё раз.'); }).finally(() => { window.clearTimeout(timeout); if (active) setLoading(false); });
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [revision]);
  return <section className="page personal-attendance-page"><div className="personal-attendance-toolbar"><button className="back" onClick={onBack} type="button"><Icon name="arrow" />{location.kind === 'course' ? 'К курсам' : 'В профиль'}</button><button className="ghost-button" disabled={loading} onClick={() => setRevision(value => value + 1)} type="button">Обновить</button></div>{loading ? <LoadingState label="Загружаем посещения…" /> : error ? <div role="alert"><p className="form-message error-text">{error}</p><button className="secondary secondary--fit" onClick={() => setRevision(value => value + 1)} type="button">Повторить</button></div> : activity && <AttendanceHistoryContent activity={activity} location={location} onNavigate={onNavigate} />}</section>;
}
