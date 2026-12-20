import { useEffect, useState } from "react";
import type { ApplicationFormField } from "./types";
import { Icon } from "./ui";

const fieldTypeLabels: Record<ApplicationFormField["type"], string> = {
  text: "Короткий текст",
  textarea: "Развёрнутый ответ",
  email: "Электронная почта",
  select: "Выбор из списка",
  team_select: "Команда мероприятия"
};

const prefillLabels: Record<ApplicationFormField["prefill"], string> = {
  none: "Не подставлять",
  full_name: "ФИО",
  telegram: "Telegram",
  educational_group: "Учебная группа"
};

type ProfileFieldPrefill = Exclude<ApplicationFormField["prefill"], "none">;

const profileFieldTemplates: Array<{
  prefill: ProfileFieldPrefill;
  label: string;
  placeholder: string;
}> = [
  { prefill: "full_name", label: "ФИО", placeholder: "Иванов Иван Иванович" },
  { prefill: "telegram", label: "Telegram", placeholder: "@username" },
  { prefill: "educational_group", label: "Учебная группа", placeholder: "БИВТ-25-1" }
];

function newField(): ApplicationFormField {
  return {
    id: `field_${crypto.randomUUID().replaceAll("-", "").slice(0, 16)}`,
    label: "",
    type: "text",
    required: true,
    placeholder: "",
    help_text: "",
    prefill: "none",
    options: [],
    email_domain: null
  };
}

function newProfileField(
  prefill: ProfileFieldPrefill,
  fields: ApplicationFormField[]
): ApplicationFormField {
  const template = profileFieldTemplates.find((item) => item.prefill === prefill)!;
  const canonicalId = prefill;
  const id = fields.some((field) => field.id === canonicalId)
    ? `${canonicalId}_${crypto.randomUUID().replaceAll("-", "").slice(0, 8)}`
    : canonicalId;
  return {
    ...newField(),
    id,
    label: template.label,
    placeholder: template.placeholder,
    prefill
  };
}

function SelectOptionsTextarea({
  options,
  onChange,
}: {
  options: string[];
  onChange: (next: string[]) => void;
}) {
  const [draft, setDraft] = useState(() => options.join("\n"));
  const serialized = options.join("\n");

  useEffect(() => {
    const normalizedDraft = draft
      .split("\n")
      .map((item) => item.trim())
      .filter(Boolean)
      .join("\n");
    if (normalizedDraft !== serialized) {
      setDraft(serialized);
    }
  }, [serialized]);

  return (
    <textarea
      required
      value={draft}
      onChange={(event) => {
        const raw = event.target.value;
        setDraft(raw);
        onChange(
          raw
            .split("\n")
            .map((item) => item.trim())
            .filter(Boolean),
        );
      }}
      onBlur={() => {
        const cleaned = draft
          .split("\n")
          .map((item) => item.trim())
          .filter(Boolean);
        setDraft(cleaned.join("\n"));
        onChange(cleaned);
      }}
      placeholder={'По одному варианту на строку\nFrontend\nBackend\nДизайн'}
    />
  );
}

export function ApplicationFormBuilder({
  value,
  onChange
}: {
  value: ApplicationFormField[];
  onChange: (fields: ApplicationFormField[]) => void;
}) {
  const update = (index: number, patch: Partial<ApplicationFormField>) => {
    onChange(value.map((field, current) => current === index ? { ...field, ...patch } : field));
  };
  const move = (index: number, direction: -1 | 1) => {
    const target = index + direction;
    if (target < 0 || target >= value.length) return;
    const fields = [...value];
    [fields[index], fields[target]] = [fields[target], fields[index]];
    onChange(fields);
  };
  const addProfileField = (prefill: ProfileFieldPrefill) => {
    if (value.length >= 20 || value.some((field) => field.prefill === prefill)) return;
    onChange([...value, newProfileField(prefill, value)]);
  };

  return (
    <fieldset className="admin-fieldset application-form-builder">
      <legend>Поля заявки</legend>
      <p className="inline-hint">Добавьте вопросы, которые участник заполнит перед отправкой заявки. Ответы и время подачи будут видны в разделе «Заявки»</p>
      <section className="application-profile-fields">
        <div>
          <strong>Добавить данные из профиля</strong>
          <small>Значение подставится автоматически. Участник сможет его изменить перед отправкой заявки</small>
        </div>
        <div className="application-profile-fields__actions">
          {profileFieldTemplates.map((item) => {
            const added = value.some((field) => field.prefill === item.prefill);
            return (
              <button
                className="secondary secondary--fit"
                disabled={added || value.length >= 20}
                key={item.prefill}
                onClick={() => addProfileField(item.prefill)}
                type="button"
              >
                <Icon name={added ? "check" : "plus"} size={16} />
                {item.label}{added ? " · добавлено" : ""}
              </button>
            );
          })}
        </div>
      </section>
      {value.map((field, index) => (
        <section className="application-form-field-editor" key={field.id}>
          <div className="application-form-field-editor__heading">
            <strong>{field.label || `Поле ${index + 1}`}</strong>
            <div className="row-actions">
              <button aria-label="Переместить поле выше" disabled={index === 0} onClick={() => move(index, -1)} type="button">↑</button>
              <button aria-label="Переместить поле ниже" disabled={index === value.length - 1} onClick={() => move(index, 1)} type="button">↓</button>
              <button aria-label="Удалить поле" className="button-danger-subtle" onClick={() => onChange(value.filter((_, current) => current !== index))} type="button"><Icon name="trash" size={16} /></button>
            </div>
          </div>
          <div className="form-grid">
            <label>Название поля<input required maxLength={120} value={field.label} onChange={(event) => update(index, { label: event.target.value })} placeholder="Например, роль в команде" /></label>
            <label>Тип поля<select value={field.type} onChange={(event) => {
              const type = event.target.value as ApplicationFormField["type"];
              update(index, {
                type,
                options: type === "select" ? field.options : [],
                email_domain: type === "email" ? field.email_domain : null
              });
            }}>{Object.entries(fieldTypeLabels).map(([type, label]) => <option key={type} value={type}>{label}</option>)}</select></label>
          </div>
          <div className="form-grid">
            <label>Подсказка в поле<input maxLength={240} value={field.placeholder} onChange={(event) => update(index, { placeholder: event.target.value })} placeholder="Пример ответа" /></label>
            <label>Данные из профиля<select value={field.prefill} onChange={(event) => update(index, { prefill: event.target.value as ApplicationFormField["prefill"] })}>{Object.entries(prefillLabels).map(([prefill, label]) => <option disabled={prefill !== "none" && value.some((item, current) => current !== index && item.prefill === prefill)} key={prefill} value={prefill}>{label}</option>)}</select>{field.prefill !== "none" && <small>Значение подставится автоматически. Участник сможет его изменить</small>}</label>
          </div>
          <label>Пояснение, если нужно<input maxLength={500} value={field.help_text} onChange={(event) => update(index, { help_text: event.target.value })} placeholder="Зачем нужен ответ или как его заполнить" /></label>
          {field.type === "select" && <label>Варианты ответа<SelectOptionsTextarea options={field.options} onChange={(options) => update(index, { options })} /><small>Не больше 50 вариантов</small></label>}
          {field.type === "email" && <label>Разрешённый домен, если нужен<input value={field.email_domain || ""} onChange={(event) => update(index, { email_domain: event.target.value.trim().replace(/^@/, "") || null })} placeholder="edu.misis.ru" /><small>Оставьте пустым, чтобы принимать любую электронную почту</small></label>}
          {field.type === "team_select" && <div className="inline-hint">Участник сможет выбрать уже зарегистрированную команду, ввести название своей или указать, что команды пока нет</div>}
          <label className="checkbox-label"><input type="checkbox" checked={field.required} onChange={(event) => update(index, { required: event.target.checked })} />Обязательное поле</label>
        </section>
      ))}
      {!value.length && <div className="application-form-builder__empty"><Icon name="book" /><span><strong>Стандартная заявка</strong><small>Участник отправит заявку без дополнительных вопросов</small></span></div>}
      <button className="secondary secondary--fit" disabled={value.length >= 20} onClick={() => onChange([...value, newField()])} type="button"><Icon name="plus" />Добавить поле</button>
    </fieldset>
  );
}
