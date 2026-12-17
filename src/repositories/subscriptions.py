SUBSCRIPTION_COLUMNS = frozenset(
    {
        "coworking",
        "hack_club",
        "design_club",
        "gamedev_club",
        "ai_club",
        "robot_club",
        "acm_club",
        "itam_digest",
    }
)

CLUB_SUBSCRIPTION_COLUMNS = SUBSCRIPTION_COLUMNS - {"coworking", "itam_digest"}
