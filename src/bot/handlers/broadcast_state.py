from aiogram.fsm.state import State, StatesGroup


class BroadcastStates(StatesGroup):
    get_text = State()
    get_date = State()
    confirm = State()
