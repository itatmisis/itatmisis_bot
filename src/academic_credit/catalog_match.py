from __future__ import annotations

import re
from typing import Any

from academic_credit.models import key

_PUNCT_RE = re.compile(r"[^0-9a-zа-яё]+", re.IGNORECASE)
_STOP_WORDS = frozenset({"и", "в", "во", "на", "по", "с", "со", "к", "о", "об", "от", "до", "для", "при", "или", "курс"})


def normalize_text(value: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", value.strip().casefold().replace("ё", "е"))
    return re.sub(r"\s+", " ", cleaned).strip()


def _tokens(value: str) -> list[str]:
    norm = normalize_text(value)
    return norm.split() if norm else []


def normalize_teacher_key(teacher: str) -> str:
    """Canonical teacher key invariant to FIO word order and punctuation.

    Examples:
        "Полевой Дмитрий Валерьевич" -> "валерьевич дмитрий полевой"
        "Дмитрий Валерьевич Полевой" -> "валерьевич дмитрий полевой"
        "Крынецкая Г. С."            -> "крынецкая г с"
        "Г. С. Крынецкая"            -> "крынецкая г с"
    """
    tokens = _tokens(teacher)
    if not tokens:
        return ""
    full_words = sorted(t for t in tokens if len(t) >= 2)
    initials = [t for t in tokens if len(t) == 1]
    if full_words:
        return " ".join([*full_words, *initials])
    return " ".join(sorted(tokens))


def catalog_canonical_key(
    kind: str, name: str, teacher: str = "", held_on: str = ""
) -> str:
    second = normalize_teacher_key(teacher) if kind == "course" else key(held_on)
    return f"{key(name)}|{second}"


def _teacher_parts(teacher: str) -> tuple[list[str], list[str]]:
    tokens = _tokens(teacher)
    return [t for t in tokens if len(t) >= 2], [t for t in tokens if len(t) == 1]


def teachers_match(left: str, right: str) -> bool:
    """Return True when two teacher strings refer to the same person.

    Handles reordered FIO ("Полевой Дмитрий Валерьевич" vs "Дмитрий Валерьевич Полевой")
    and full-name vs initials ("Крынецкая Галина Сергеевна" vs "Крынецкая Г. С.").
    """
    lk = normalize_teacher_key(left)
    rk = normalize_teacher_key(right)
    if not lk or not rk:
        return False
    if lk == rk:
        return True

    l_full, l_init = _teacher_parts(left)
    r_full, r_init = _teacher_parts(right)
    shared = set(l_full) & set(r_full)
    if not any(len(w) >= 3 for w in shared):
        return False

    # Check compatibility of remaining tokens (e.g. "галина", "сергеевна" vs "г", "с").
    l_rest_full = [w for w in l_full if w not in shared]
    r_rest_full = [w for w in r_full if w not in shared]

    # If one side has only initials left and the other has full words left, verify prefix match.
    if l_rest_full and r_init and not r_rest_full:
        l_first_letters = sorted(w[0] for w in l_rest_full)
        return sorted(r_init) == l_first_letters or all(
            ch in l_first_letters for ch in r_init
        )
    if r_rest_full and l_init and not l_rest_full:
        r_first_letters = sorted(w[0] for w in r_rest_full)
        return sorted(l_init) == r_first_letters or all(
            ch in r_first_letters for ch in l_init
        )

    # If one side has only a surname (no extra full words and no initials), allow match on surname.
    if (not l_rest_full and not l_init) or (not r_rest_full and not r_init):
        return True

    return False


def _acronym(value: str) -> str:
    tokens = _tokens(value)
    if len(tokens) < 2:
        return ""
    return "".join(t[0] for t in tokens if t)


def name_matches_catalog(name: str, item_data: dict[str, Any]) -> bool:
    target = normalize_text(name)
    if not target:
        return False
    candidates = [item_data.get("name", ""), *(item_data.get("aliases") or [])]
    return any(normalize_text(str(c)) == target for c in candidates if c)


def find_similar_catalog_items(
    items: list[dict[str, Any]],
    kind: str,
    name: str = "",
    teacher: str = "",
    limit: int = 5,
) -> list[dict[str, Any]]:
    q_name = normalize_text(name)
    q_teacher = normalize_text(teacher)
    if not q_name and not q_teacher:
        return []

    q_words = {w for w in _tokens(name) if len(w) >= 3 and w not in _STOP_WORDS}
    q_teacher_words = {w for w in _tokens(teacher) if len(w) >= 3}

    scored: list[tuple[int, dict[str, Any], list[str]]] = []
    for item in items:
        data = item.get("data") or {}
        item_name = str(data.get("name") or "")
        item_aliases = [str(a) for a in (data.get("aliases") or []) if a]
        item_teacher = str(data.get("teacher") or "")

        all_names = [item_name, *item_aliases]
        norm_names = [normalize_text(n) for n in all_names if n]

        score = 0
        reasons: list[str] = []

        if q_name:
            if q_name in norm_names:
                score += 100
                reasons.append("exact_name_or_alias")
            elif len(q_name) >= 3 and any(
                q_name in cand or cand in q_name for cand in norm_names if len(cand) >= 3
            ):
                score += 65
                reasons.append("substring_name")
            elif len(q_name) >= 3 and any(
                _acronym(cand) == q_name or (len(_acronym(q_name)) >= 3 and _acronym(q_name) == cand)
                for cand in norm_names
            ):
                score += 75
                reasons.append("acronym_match")
            elif q_words:
                best_overlap = 0.0
                for cand in norm_names:
                    c_words = {w for w in cand.split() if len(w) >= 3 and w not in _STOP_WORDS}
                    if not c_words:
                        continue
                    inter = len(q_words & c_words)
                    if inter:
                        ratio = inter / min(len(q_words), len(c_words))
                        if ratio > best_overlap:
                            best_overlap = ratio
                if best_overlap >= 0.5:
                    score += int(round(55 * best_overlap))
                    reasons.append("word_overlap")

        if kind == "course" and q_teacher and item_teacher:
            if teachers_match(teacher, item_teacher):
                score += 50
                reasons.append("teacher_match")
            elif q_teacher_words:
                t_words = {w for w in _tokens(item_teacher) if len(w) >= 3}
                if q_teacher_words & t_words:
                    score += 35
                    reasons.append("teacher_surname")

        if score < 35:
            continue

        if item.get("verified"):
            score += 15
        if data.get("restricted"):
            score += 5

        scored.append((score, item, reasons))

    scored.sort(
        key=lambda row: (
            not bool(row[1].get("verified")),
            -row[0],
            not bool((row[1].get("data") or {}).get("restricted")),
            str((row[1].get("data") or {}).get("name") or "").casefold(),
        )
    )
    return [
        {"item": item, "score": score, "reasons": reasons}
        for score, item, reasons in scored[:limit]
    ]
