import typing as tp

from aiogram import Router

from .coworking_admin import router as admin_router
from .coworking_user import router as user_router


router: tp.Final[Router] = Router(name="coworking")
router.include_routers(user_router, admin_router)
