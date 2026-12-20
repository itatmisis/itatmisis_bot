import { useEffect, useState } from "react";
import { adminApi as api } from "./api";
import type { AttributionCatalog, EventSummary } from "../types";
import { EmptyState, SectionHeading } from "../ui";
import { AttributionFields, countRu, slugify } from "./shared";

type BackfillCandidate = {
  entity_type: "event" | "series" | "article";
  id: number;
  title: string;
  attribution: EventSummary["attribution"];
};

export function AttributionManager() {
  const [catalog, setCatalog] = useState<AttributionCatalog>();
  const [candidates, setCandidates] = useState<BackfillCandidate[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [origin, setOrigin] = useState("own");
  const [activityTypeId, setActivityTypeId] = useState("");
  const [semesterId, setSemesterId] = useState("");
  const [leadClubId, setLeadClubId] = useState("");
  const [participatingClubIds, setParticipatingClubIds] = useState<number[]>(
    [],
  );
  const [partnerIds, setPartnerIds] = useState<number[]>([]);
  const [unitTitle, setUnitTitle] = useState("");
  const [unitSlug, setUnitSlug] = useState("");
  const [unitType, setUnitType] = useState("club");
  const [partnerTitle, setPartnerTitle] = useState("");
  const [partnerSlug, setPartnerSlug] = useState("");
  const [message, setMessage] = useState<string>();

  const load = () => {
    void Promise.all([
      api.attributionCatalog(),
      api.adminEvents(),
      api.series(true),
      api.adminArticles(),
    ])
      .then(([nextCatalog, events, seriesItems, articles]) => {
        setCatalog(nextCatalog);
        setSemesterId(
          (current) =>
            current ||
            String(
              nextCatalog.semesters.find((item) => item.status === "active")
                ?.id || "",
            ),
        );
        setLeadClubId(
          (current) =>
            current ||
            (nextCatalog.units.length === 1
              ? String(nextCatalog.units[0].id)
              : ""),
        );
        const items: BackfillCandidate[] = [
          ...events.map((item) => ({
            entity_type: "event" as const,
            id: item.id,
            title: item.title,
            attribution: item.attribution,
          })),
          ...seriesItems.map((item) => ({
            entity_type: "series" as const,
            id: item.id,
            title: item.title,
            attribution: item.attribution,
          })),
          ...articles
            .filter((item) => !["about", "help"].includes(item.article_type))
            .map((item) => ({
              entity_type: "article" as const,
              id: item.id,
              title: item.title,
              attribution: item.attribution,
            })),
        ];
        setCandidates(
          items.filter(
            (item) =>
              item.attribution.activity_origin === "unknown" ||
              !item.attribution.activity_type_id ||
              !item.attribution.lead_club_id,
          ),
        );
      })
      .catch((reason) =>
        setMessage(
          reason instanceof Error
            ? reason.message
            : "Не удалось загрузить старые материалы",
        ),
      );
  };
  useEffect(load, []);

  const backfill = async (event: React.FormEvent) => {
    event.preventDefault();
    const chosen = candidates.filter((item) =>
      selected.includes(`${item.entity_type}-${item.id}`),
    );
    if (!chosen.length) {
      setMessage("Выберите хотя бы один объект.");
      return;
    }
    try {
      const result = await api.backfillAttribution(
        chosen.map((item) => ({
          entity_type: item.entity_type,
          entity_id: item.id,
          activity_origin: origin,
          activity_type_id: Number(activityTypeId),
          semester_id: semesterId ? Number(semesterId) : null,
          lead_club_id: Number(leadClubId),
          participating_club_ids: participatingClubIds,
          partner_ids: partnerIds,
        })),
      );
      setSelected([]);
      setMessage(
        `Атрибуция сохранена для ${countRu(result.updated, "объекта", "объектов", "объектов")} без изменения адресов.`,
      );
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось заполнить данные",
      );
    }
  };

  const createUnit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await api.createOrganizationUnit({
        community_id: 1,
        slug: unitSlug,
        title: unitTitle,
        unit_type: unitType,
      });
      setUnitTitle("");
      setUnitSlug("");
      setMessage("Каноническая единица создана.");
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error ? reason.message : "Не удалось создать единицу",
      );
    }
  };

  const createPartner = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      await api.createPartner({
        community_id: 1,
        slug: partnerSlug,
        title: partnerTitle,
      });
      setPartnerTitle("");
      setPartnerSlug("");
      setMessage("Партнёр добавлен.");
      load();
    } catch (reason) {
      setMessage(
        reason instanceof Error
          ? reason.message
          : "Не удалось добавить партнёра",
      );
    }
  };

  return (
    <>
      <SectionHeading
        title="Атрибуция"
        caption="Клубы, программы, партнёры и старые материалы"
      />
      {message && (
        <p className="form-message" role="status">
          {message}
        </p>
      )}
      <div className="admin-form-grid">
        <form
          className="admin-form"
          onSubmit={(event) => void createUnit(event)}
        >
          <h3>Новый клуб или программа</h3>
          <label>
            Системный адрес
            <input
              required
              pattern="[a-z0-9][a-z0-9_-]+"
              value={unitSlug}
              onChange={(event) => setUnitSlug(event.target.value)}
            />
          </label>
          <label>
            Название
            <input
              required
              value={unitTitle}
              onChange={(event) => {
                setUnitTitle(event.target.value);
                if (!unitSlug)
                  setUnitSlug(slugify(event.target.value).replaceAll("-", "_"));
              }}
            />
          </label>
          <label>
            Тип
            <select
              value={unitType}
              onChange={(event) => setUnitType(event.target.value)}
            >
              <option value="club">Клуб</option>
              <option value="program">Программа</option>
              <option value="platform_unit">Подразделение платформы</option>
            </select>
          </label>
          <button className="secondary" type="submit">
            Добавить
          </button>
        </form>
        <form
          className="admin-form"
          onSubmit={(event) => void createPartner(event)}
        >
          <h3>Новый партнёр</h3>
          <label>
            Название
            <input
              required
              value={partnerTitle}
              onChange={(event) => {
                setPartnerTitle(event.target.value);
                if (!partnerSlug)
                  setPartnerSlug(
                    slugify(event.target.value).replaceAll("-", "_"),
                  );
              }}
            />
          </label>
          <label>
            Системный адрес
            <input
              required
              pattern="[a-z0-9][a-z0-9_-]+"
              value={partnerSlug}
              onChange={(event) => setPartnerSlug(event.target.value)}
            />
          </label>
          <button className="secondary" type="submit">
            Добавить
          </button>
        </form>
      </div>
      <form className="admin-form" onSubmit={(event) => void backfill(event)}>
        <h3>Заполнение старых данных</h3>
        <p className="inline-hint">
          Выберите объекты одной категории и примените проверенную атрибуцию.
          Публичные адреса не меняются.
        </p>
        <div className="admin-list">
          {candidates.map((item) => {
            const key = `${item.entity_type}-${item.id}`;
            return (
              <label className="checkbox-label option-card" key={key}>
                <input
                  type="checkbox"
                  checked={selected.includes(key)}
                  onChange={(event) =>
                    setSelected((values) =>
                      event.target.checked
                        ? [...values, key]
                        : values.filter((id) => id !== key),
                    )
                  }
                />
                <span>
                  <strong>{item.title}</strong>
                  <small>
                    {item.entity_type} · ID {item.id}
                  </small>
                </span>
              </label>
            );
          })}
        </div>
        {!candidates.length && (
          <EmptyState
            icon="check"
            title="Старые данные заполнены"
            text="Все опубликованные объекты имеют минимальную атрибуцию."
          />
        )}
        <AttributionFields
          catalog={catalog}
          origin={origin}
          setOrigin={setOrigin}
          activityTypeId={activityTypeId}
          setActivityTypeId={setActivityTypeId}
          semesterId={semesterId}
          setSemesterId={setSemesterId}
          leadClubId={leadClubId}
          setLeadClubId={setLeadClubId}
          participatingClubIds={participatingClubIds}
          setParticipatingClubIds={setParticipatingClubIds}
          partnerIds={partnerIds}
          setPartnerIds={setPartnerIds}
        />
        <button className="primary" disabled={!selected.length} type="submit">
          Применить к {selected.length} объектам
        </button>
      </form>
    </>
  );
}
