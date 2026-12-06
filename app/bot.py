from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from app.config import settings

bot = Bot(token=settings.bot_token)
dp = Dispatcher(storage=MemoryStorage())

bot_meta = {"username": ""}
