import { useEffect, useRef, useState } from 'react';
import { calendarDateError, calendarDateLabel, parseCalendarDate } from './dates';

export function DateInput({ value, onChange, min = '', max = '', required = false, disabled = false }: {
  value: string; onChange: (value: string) => void; min?: string; max?: string; required?: boolean; disabled?: boolean;
}) {
  const [text, setText] = useState(() => calendarDateLabel(value));
  const [touched, setTouched] = useState(false);
  const lastEmitted = useRef(value), input = useRef<HTMLInputElement>(null);
  const error = calendarDateError(text, min, max, required);
  useEffect(() => {
    if (value !== lastEmitted.current) {
      lastEmitted.current = value;
      setText(calendarDateLabel(value));
      setTouched(false);
    }
  }, [value]);
  useEffect(() => { input.current?.setCustomValidity(error); }, [error]);
  return <>
    <input ref={input} type="text" inputMode="numeric" autoComplete="off" placeholder="ДД.ММ.ГГГГ" maxLength={10} required={required} disabled={disabled} value={text} aria-invalid={!!error && touched} onChange={event => {
      const next = event.target.value;
      setText(next);
      const parsed = parseCalendarDate(next) || '';
      lastEmitted.current = parsed;
      event.target.setCustomValidity(calendarDateError(next, min, max, required));
      onChange(parsed);
    }} onBlur={() => {
      setTouched(true);
      const parsed = parseCalendarDate(text);
      if (parsed) setText(calendarDateLabel(parsed));
    }} />
    <small>Например, 12.09.2026 — 12 сентября.</small>
    {touched && error && <small className="ac-error" role="alert">{error}</small>}
  </>;
}
