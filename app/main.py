import asyncio
import logging
from contextlib import asynccontextmanager

from aiogram.types import Update
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from app.bot import bot, bot_meta, dp
from app.config import settings
from app.database import db
from app.handlers import register_handlers
from app.scheduler import start_scheduler, stop_scheduler
from app.utils import today_tashkent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

_polling_task: asyncio.Task | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _polling_task
    await db.connect()
    register_handlers(dp)

    me = await bot.get_me()
    bot_meta["username"] = me.username or ""
    logger.info(
        "Bot ishga tushdi: @%s | Yaratuvchi: %s (%s)",
        bot_meta["username"],
        settings.creator_name,
        settings.creator_username,
    )

    if settings.webhook_url:
        webhook_endpoint = f"{settings.webhook_url}/webhook"
        await bot.set_webhook(
            url=webhook_endpoint,
            secret_token=settings.webhook_secret,
            drop_pending_updates=False,
        )
        logger.info("Webhook ulandi: %s", webhook_endpoint)
    else:
        await bot.delete_webhook(drop_pending_updates=False)
        _polling_task = asyncio.create_task(dp.start_polling(bot))
        logger.info("WEBHOOK_URL bo'sh — polling rejimi ishga tushdi.")

    start_scheduler()
    yield

    stop_scheduler()
    if _polling_task and not _polling_task.done():
        _polling_task.cancel()
    await bot.session.close()
    await db.close()


app = FastAPI(title="O'quv Markaz Telegram Bot", lifespan=lifespan)


@app.get("/")
@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "bot": bot_meta.get("username", ""),
        "creator": f"{settings.creator_name} ({settings.creator_username})",
        "date": today_tashkent().isoformat(),
    }


@app.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    if settings.webhook_secret and x_telegram_bot_api_secret_token != settings.webhook_secret:
        raise HTTPException(status_code=403, detail="Noto'g'ri webhook kaliti")
    data = await request.json()
    update = Update.model_validate(data)
    await dp.feed_update(bot, update)
    return JSONResponse({"ok": True})
