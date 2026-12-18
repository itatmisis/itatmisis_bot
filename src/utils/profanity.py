from __future__ import annotations

import re
import unicodedata

_INVISIBLE_CHARS_RE = re.compile(r"[\u00ad\u034f\u061c\u200b-\u200f\u2060\ufeff]")
_EDGE_PUNCT_RE = re.compile(r"^[\W_]+|[\W_]+$")
_INNER_SEPARATOR_RE = re.compile(r"(?<=[^\W_])[\W_](?=[^\W_])")
_SUBTOKEN_SPLIT_RE = re.compile(r"[\W_]+")
_REPEAT_3PLUS_RE = re.compile(r"([^\W\d_])\1{2,}")
_CYRILLIC_RE = re.compile(r"[а-я]")
_LATIN_RE = re.compile(r"[a-z]")

_CYRILLIC_LOOKALIKES = str.maketrans(
    {
        "a": "а",
        "e": "е",
        "o": "о",
        "p": "р",
        "c": "с",
        "x": "х",
        "y": "у",
        "k": "к",
        "m": "м",
        "t": "т",
        "h": "н",
        "3": "з",
        "0": "о",
        "6": "б",
    }
)

_LATIN_LEET = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "@": "a",
        "$": "s",
    }
)

_RU_PROFANITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    # хуй / хуя / хуе / хуё(->хуе) / хуи / хую with safe Russian prefixes
    re.compile(
        r"^(?:на|по|о|а|об|от|до|за|при|про|пере|под|вы|в|с|у|раз|рас|из|ис|ни|не|без|бес|пол|трех)?ху(?:й|я|е|и|ю)"
    ),
    # пизд (no normal Russian words contain this root)
    re.compile(r"пизд"),
    # еб- root: bare word start, hard/soft-sign prefixes (в/с require ъ/ь to protect веб/вебинар/себе),
    # and safe verbal/compound prefixes
    re.compile(
        r"^(?:(?:(?:за|на|по|вы|до|пере|при|про|у|о|от|под|об|раз|рас|из|ис|не|недо|долбо|мозго|руко|жопо|зло|осто|супер|мега)[ъь]?)|(?:[вс][ъь]))?еб(?:а|л|у|н|ы|и|о|к|т|с|$)"
    ),
    # бля / блять / бляд-
    re.compile(r"^(?:бля(?:$|ть$|тск|цк|н|с)|(?:вы|за|на|по|про|раз|рас|от|до|пере|при|с)?бляд)"),
    # мудак / мудил
    re.compile(r"(?:мудак|мудач|мудил)"),
    # гандон / гондон
    re.compile(r"(?:гандон|гондон)"),
    # шлюх
    re.compile(r"шлюх"),
    # сука / сучк (anchored to protect барсука)
    re.compile(r"^(?:сук(?:а|и|у|е|ой|ами|ах)$|сучк|сучар|сучий|сучь[яеию])"),
    # пидор / пидар (anchored to protect скипидар)
    re.compile(r"^пид[оа]р"),
    # залуп
    re.compile(r"^залуп"),
    # дроч
    re.compile(r"^(?:за|на|по|вы|до|пере|при|про|под|от|об|раз|с|у)?дроч"),
)

_EN_PROFANITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:mother|cluster|mind|un)?fuck"),
    re.compile(r"^(?:bull|dip|horse|dog|bat|ape|holy)?shit"),
    re.compile(r"^(?:sonofa)?bitch"),
    re.compile(r"^cunt"),
    re.compile(r"^asshole"),
    re.compile(r"^dickhead"),
)

_MASKED_PROFANITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^х[*@#$%^&!?._-](?:й|я|е|и)"),
    re.compile(r"^п[*@#$%^&!?._-]зд"),
    re.compile(r"^б[*@#$%^&!?._-]я(?:$|д|т)"),
    re.compile(r"^е[*@#$%^&!?._-]а(?:т|л|н)"),
    re.compile(r"^f[*@#$%^&!?._-]ck"),
    re.compile(r"^sh[*@#$%^&!?._-]t"),
    re.compile(r"^b[*@#$%^&!?._-]tch"),
    re.compile(r"^c[*@#$%^&!?._-]nt"),
    re.compile(r"^a[*@#$%^&!?._-]shole"),
)


def _normalize_base(text: str) -> str:
    cleaned = _INVISIBLE_CHARS_RE.sub("", text)
    return unicodedata.normalize("NFKC", cleaned).casefold().replace("ё", "е")


def _repeat_variants(token: str) -> tuple[str, ...]:
    collapsed_one = _REPEAT_3PLUS_RE.sub(r"\1", token)
    if collapsed_one == token:
        return (token,)
    collapsed_two = _REPEAT_3PLUS_RE.sub(r"\1\1", token)
    if collapsed_two == collapsed_one:
        return (token, collapsed_one)
    return (token, collapsed_one, collapsed_two)


def _matches_russian(token: str) -> bool:
    for candidate in _repeat_variants(token):
        if any(pattern.search(candidate) for pattern in _RU_PROFANITY_PATTERNS):
            return True
    return False


def _matches_english(token: str) -> bool:
    for candidate in _repeat_variants(token):
        if any(pattern.search(candidate) for pattern in _EN_PROFANITY_PATTERNS):
            return True
    return False


def _check_token(raw_token: str) -> bool:
    token = _EDGE_PUNCT_RE.sub("", raw_token)
    if not token:
        return False

    if any(pattern.search(token) for pattern in _MASKED_PROFANITY_PATTERNS):
        return True

    candidates: list[str] = [token]
    collapsed = _INNER_SEPARATOR_RE.sub("", token)
    if collapsed and collapsed != token:
        candidates.append(collapsed)
    for sub in _SUBTOKEN_SPLIT_RE.split(token):
        if sub and sub not in candidates:
            candidates.append(sub)

    for candidate in candidates:
        has_cyr = bool(_CYRILLIC_RE.search(candidate))
        has_lat = bool(_LATIN_RE.search(candidate))

        if has_cyr:
            mapped_ru = candidate.translate(_CYRILLIC_LOOKALIKES)
            if _matches_russian(mapped_ru):
                return True

        if has_lat or not has_cyr:
            if _matches_english(candidate):
                return True
            leet_en = candidate.translate(_LATIN_LEET)
            if leet_en != candidate and _matches_english(leet_en):
                return True

    return False


def contains_profanity(text: str | None) -> bool:
    if not text or not text.strip():
        return False

    normalized = _normalize_base(text)
    for raw_token in normalized.split():
        if _check_token(raw_token):
            return True
    return False


def validate_clean_text(text: str | None, *, field_label: str = "Поле") -> str | None:
    if text is None:
        return None
    if contains_profanity(text):
        raise ValueError(f"{field_label} содержит недопустимую лексику")
    return text
