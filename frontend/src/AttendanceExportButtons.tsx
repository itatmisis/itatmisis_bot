import { useEffect, useRef, useState } from "react";

import { adminApi as api } from "./admin/api";
import { savePreparedDownload, type PreparedDownload } from "./downloads";
import { Icon } from "./ui";

export function AttendanceExportButtons({ scope, resourceId, label }: {
  scope: "occurrence" | "event" | "series";
  resourceId: number;
  label: string;
}) {
  const [busy, setBusy] = useState<"csv" | "xlsx" | "matrix">();
  const [message, setMessage] = useState<string>();
  const [file, setFile] = useState<PreparedDownload>();
  const currentRequest = useRef(0);
  useEffect(() => {
    currentRequest.current += 1;
    setBusy(undefined);
    setMessage(undefined);
    setFile(undefined);
    return () => { currentRequest.current += 1; };
  }, [scope, resourceId]);
  useEffect(() => {
    if (!file) return;
    const timer = window.setTimeout(() => setFile(undefined), file.expires_in * 1000);
    return () => window.clearTimeout(timer);
  }, [file]);

  const download = async (format: "csv" | "xlsx", layout: "records" | "matrix" = "records") => {
    if (busy) return;
    const requestId = ++currentRequest.current;
    setBusy(layout === "matrix" ? "matrix" : format);
    setMessage(undefined);
    setFile(undefined);
    try {
      const prepared = await api.prepareAttendanceExport(scope, resourceId, format, layout);
      if (requestId !== currentRequest.current) return;
      setFile(prepared);
      const result = await savePreparedDownload(prepared);
      if (requestId !== currentRequest.current) return;
      setMessage(result === "cancelled" ? "Скачивание отменено"
        : result === "opened" ? "Файл открыт в браузере для скачивания"
        : "Скачивание началось");
    } catch (error) {
      if (requestId !== currentRequest.current) return;
      setMessage(error instanceof Error ? error.message : "Не удалось скачать посещаемость. Попробуйте ещё раз.");
    } finally {
      if (requestId === currentRequest.current) setBusy(undefined);
    }
  };

  return (
    <div className="attendance-export" role="group" aria-label={label} aria-busy={Boolean(busy)}>
      <strong>{label}</strong>
      <div className="attendance-export__actions">
        {scope === "series" && <button className="secondary" type="button" disabled={Boolean(busy)} onClick={() => void download("xlsx", "matrix")}>
          <Icon name="external" size={16} />{busy === "matrix" ? "Готовим таблицу…" : "Таблица по занятиям — Excel"}
        </button>}
        <button className="secondary" type="button" disabled={Boolean(busy)} onClick={() => void download("xlsx")}>
          <Icon name="external" size={16} />{busy === "xlsx" ? "Готовим Excel…" : "Скачать Excel"}
        </button>
        <button className="secondary" type="button" disabled={Boolean(busy)} onClick={() => void download("csv")}>
          {busy === "csv" ? "Готовим CSV…" : "Скачать CSV"}
        </button>
      </div>
      {scope === "series" && <small>В таблице по занятиям: человек — строка, занятие с отметками — колонка.</small>}
      {message && <p className="form-message" role="status">{message}</p>}
      {file && <a href={file.url} download={file.filename} target="_blank" rel="noopener noreferrer">Открыть файл · ссылка на 5 минут</a>}
    </div>
  );
}
