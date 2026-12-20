import typing as tp

from aiogram import Router

from .broadcast_flow import router as flow_router


router: tp.Final[Router] = Router(name="broadcast")
router.include_router(flow_router)
