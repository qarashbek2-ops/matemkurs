from aiogram import Dispatcher

from app.handlers.admin_broadcast import router as admin_broadcast_router
from app.handlers.admin_core import router as admin_core_router
from app.handlers.admin_daily import router as admin_daily_router
from app.handlers.common import router as common_router
from app.handlers.parent import router as parent_router
from app.handlers.student import router as student_router


def register_handlers(dp: Dispatcher) -> None:
    dp.include_router(admin_core_router)
    dp.include_router(admin_daily_router)
    dp.include_router(admin_broadcast_router)
    dp.include_router(common_router)
    dp.include_router(student_router)
    dp.include_router(parent_router)
