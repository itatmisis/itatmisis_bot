from dataclasses import dataclass
import typing as tp
import datetime as dt

COWORKING_STATUS = tp.Literal["open", "close"]
COWORKING_ACTIONS = tp.Literal["open", "close", "gain_control"]


@dataclass
class CoworkingStatus:
    """Статус коворкинга

    Attributes
    ----------
    responsible_mention : str
        упоминание ответственного за коворкинг
    status : COWORKING_STATUS
        open/close
    duration: int
        время, на которое закрыт коворкинг (в минутах)
    time: datetime.datetime
        время, когда был установлен статус
    """

    OPEN: tp.ClassVar[tp.Literal["open"]] = "open"
    CLOSE: tp.ClassVar[tp.Literal["close"]] = "close"
    GAIN_CONTROL: tp.ClassVar[tp.Literal["gain_control"]] = "gain_control"

    responsible_mention: str
    status: tp.Annotated[str, COWORKING_STATUS]
    duration: tp.Optional[int]
    time: dt.datetime
    responsible_id: int | None = None
    responsible_name: str | None = None
    responsible_username: str | None = None
