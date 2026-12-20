from __future__ import annotations

from pydantic import BaseModel

from utils.profanity import validate_clean_text


LOOKING_FOR_OPTIONS: dict[str, str] = {
    "designer": "Дизайнера",
    "motion_designer": "Моушен-дизайнера",
    "developer": "Разработчика",
    "event_organizer": "Организатора мероприятий",
    "hackathon_team": "Команду на хакатон",
    "project_partner": "Соавтора проекта",
    "study_buddy": "Напарника для учёбы",
    "mentor": "Ментора",
}

CAN_HELP_WITH_OPTIONS: dict[str, str] = {
    "ui_ux_design": "UI/UX-дизайном",
    "motion_design": "Моушен-дизайном",
    "development": "Разработкой",
    "data_ml": "Data/ML",
    "event_organizing": "Организацией мероприятий",
    "hackathons": "Хакатонами",
    "public_speaking": "Выступлениями",
    "career": "Карьерой и стажировками",
}

CUSTOM_TAG_PREFIX = "custom:"
MAX_CUSTOM_TAG_LENGTH = 64
MAX_CUSTOM_TAG_WORDS = 4


class CollaborationTag(BaseModel):
    key: str
    label: str


class CollaborationFacet(CollaborationTag):
    count: int = 0


class CollaborationFacets(BaseModel):
    looking_for: list[CollaborationFacet]
    can_help_with: list[CollaborationFacet]


def normalize_selection(
    values: list[str] | None,
    options: dict[str, str],
) -> list[str] | None:
    if values is None:
        return None
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in values:
        value = raw_value.strip()
        option_key = value.lower()
        if option_key in options:
            result = option_key
            identity = option_key
        elif option_key.startswith(CUSTOM_TAG_PREFIX):
            label = " ".join(value[len(CUSTOM_TAG_PREFIX) :].split())
            if (
                not label
                or len(label) > MAX_CUSTOM_TAG_LENGTH
                or len(label.split()) > MAX_CUSTOM_TAG_WORDS
                or not label.isprintable()
            ):
                raise ValueError("invalid custom collaboration tag")
            validate_clean_text(label, field_label="Тег")
            result = f"{CUSTOM_TAG_PREFIX}{label}"
            identity = f"{CUSTOM_TAG_PREFIX}{label.casefold()}"
        else:
            raise ValueError("unsupported collaboration tag")
        if identity not in seen:
            normalized.append(result)
            seen.add(identity)
    return normalized


def public_tags(values: list[str] | None, options: dict[str, str]) -> list[CollaborationTag]:
    result: list[CollaborationTag] = []
    for key in values or []:
        label = options.get(key)
        if label is None and key.lower().startswith(CUSTOM_TAG_PREFIX):
            custom_label = " ".join(key[len(CUSTOM_TAG_PREFIX) :].split())
            if custom_label:
                label = custom_label
        if label is not None:
            result.append(CollaborationTag(key=key, label=label))
    return result
