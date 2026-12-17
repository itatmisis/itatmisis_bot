from aiogram.fsm.state import State, StatesGroup


class CoworkingStatusState(StatesGroup):
    duration = State()
