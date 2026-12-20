from __future__ import annotations

from collections.abc import Mapping, Sequence
import json

from community.events import ApplicationFormField


CANONICAL_APPLICATION_FIELDS = {
    "full_name": {"full_name", "fio"},
    "telegram": {"telegram", "telegram_username"},
    "educational_group": {"educational_group", "academic_group"},
}


def canonical_application_field(field: ApplicationFormField, prefill: str) -> bool:
    return (
        field.prefill == prefill
        or field.id in CANONICAL_APPLICATION_FIELDS[prefill]
    )


def application_identity_answer(
    answers: Mapping[str, str],
    fields: Sequence[ApplicationFormField],
    prefill: str,
    fallback: str | None,
) -> str:
    """Prefer the participant's own registration answer to their current profile."""
    for field in fields:
        if canonical_application_field(field, prefill):
            answer = answers.get(field.id, "").strip()
            if answer:
                return answer
    return (fallback or "").strip()


def with_registration_identity(row: Mapping) -> dict:
    """Resolve identity using only the application joined to this person and event."""
    values = dict(row)
    answers = values.pop("form_answers", None) or {}
    snapshot = values.pop("form_snapshot", None) or []
    if isinstance(answers, str):
        answers = json.loads(answers)
    if isinstance(snapshot, str):
        snapshot = json.loads(snapshot)
    fields = [ApplicationFormField.model_validate(field) for field in snapshot]
    values["display_name"] = application_identity_answer(
        answers, fields, "full_name", values["display_name"]
    )
    values["educational_group"] = application_identity_answer(
        answers, fields, "educational_group", values.get("educational_group")
    ) or None
    return values
