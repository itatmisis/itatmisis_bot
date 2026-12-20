from repositories.users.models import TelegramUser


def get_admin_invite_link(bot_name: str, token: str) -> str:
    return f"https://t.me/{bot_name}?start={token}"


def get_event_registration_link(bot_name: str, event_id: int) -> str:
    if event_id <= 0:
        raise ValueError("event_id must be positive")
    username = bot_name.strip().lstrip("@")
    if not username:
        raise ValueError("bot_name must not be empty")
    return f"https://t.me/{username}?start=register_{event_id}"


def get_event_open_link(bot_name: str, event_id: int) -> str:
    if event_id <= 0:
        raise ValueError("event_id must be positive")
    username = bot_name.strip().lstrip("@")
    if not username:
        raise ValueError("bot_name must not be empty")
    return f"https://t.me/{username}?start=event_{event_id}"


def _mini_app_prefix(bot_name: str, short_name: str) -> str | None:
    username = bot_name.strip().lstrip("@")
    normalized_short_name = short_name.strip()
    if not username:
        raise ValueError("bot_name must not be empty")
    if not normalized_short_name:
        return None
    if (
        not normalized_short_name.isascii()
        or not normalized_short_name.replace("_", "a").isalnum()
        or not 3 <= len(normalized_short_name) <= 30
    ):
        raise ValueError(
            "mini app short_name must be 3-30 letters, digits, or underscores"
        )
    return f"https://t.me/{username}/{normalized_short_name}"


def get_event_mini_app_link(
    bot_name: str,
    event_id: int,
    short_name: str = "",
) -> str:
    if event_id <= 0:
        raise ValueError("event_id must be positive")
    prefix = _mini_app_prefix(bot_name, short_name)
    if prefix is None:
        return get_event_open_link(bot_name, event_id)
    return f"{prefix}?startapp=event_{event_id}"


def get_event_application_link(
    bot_name: str,
    event_id: int,
    short_name: str = "",
) -> str:
    if event_id <= 0:
        raise ValueError("event_id must be positive")
    prefix = _mini_app_prefix(bot_name, short_name)
    if prefix is None:
        return get_event_registration_link(bot_name, event_id)
    return f"{prefix}?startapp=apply_{event_id}"


def get_user_mention(tg_user: TelegramUser) -> str:
    return (
        f"@{tg_user.username}"
        if tg_user.username
        else f'<a href="tg://user?id={tg_user.tg_id}">{tg_user.first_name}</a>'
    )
