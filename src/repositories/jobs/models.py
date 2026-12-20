from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class ScheduledJob:
    id: str
    kind: str
    run_at: datetime
    payload: dict[str, Any]
    attempts: int
