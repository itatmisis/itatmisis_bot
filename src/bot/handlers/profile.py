import typing as tp

from aiogram import Router

from .profile_admin import router as admin_router
from .profile_user import router as user_router


router: tp.Final[Router] = Router(name="profile")
router.include_routers(user_router, admin_router)
