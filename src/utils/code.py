import secrets


def create_invite_code(admin_id: int) -> str:
    del admin_id  # retained for backwards-compatible call sites
    return secrets.token_urlsafe(24)
