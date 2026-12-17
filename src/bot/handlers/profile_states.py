from aiogram.fsm.state import State, StatesGroup


class ProfileForm(StatesGroup):
    editing = State()
    public_name = State()
    fio = State()
    email = State()
    educational_group = State()
    portfolio_link = State()
    majors = State()
    skills = State()
    external_links = State()
    mentor_status = State()
    company = State()
    is_alumni = State()


class ProfileAdminForm(StatesGroup):
    timestamp = State()
