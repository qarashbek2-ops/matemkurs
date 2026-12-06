import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.bot import bot
from app.config import settings
from app.database import db
from app.utils import (
    TASHKENT_TZ,
    build_payment_reminder_message,
    current_month_key,
    safe_send_message,
    today_tashkent,
)

logger = logging.getLogger(__name__)
scheduler = AsyncIOScheduler(timezone=TASHKENT_TZ)


async def send_monthly_payment_reminders(
    month_key: str | None = None,
    custom_note: str = "",
    force: bool = False,
) -> dict:
    target_month = month_key or current_month_key()
    payments = await db.get_payments_for_month(target_month)

    sent = 0
    failed = 0
    unlinked = 0
    skipped = 0

    for item in payments:
        if item["status"] == "paid":
            skipped += 1
            continue
        if not force and item["last_reminded_at"] is not None:
            skipped += 1
            continue
        parent_tg = item["parent_telegram_id"] or item.get("student_telegram_id")
        if not parent_tg:
            unlinked += 1
            continue

        text = build_payment_reminder_message(
            student_name=item["full_name"],
            month_key=target_month,
            custom_note=custom_note,
        )
        ok, detail = await safe_send_message(bot, parent_tg, text)
        await db.log_notification(
            student_id=item["student_id"],
            recipient_telegram_id=parent_tg,
            notif_type="payment",
            status="sent" if ok else "failed",
            detail=detail,
        )
        if ok:
            await db.mark_payment_reminded(item["student_id"], target_month)
            sent += 1
        else:
            failed += 1

    return {
        "month_key": target_month,
        "sent": sent,
        "failed": failed,
        "unlinked": unlinked,
        "skipped": skipped,
    }


async def _daily_check_payment_job() -> None:
    """Har kuni 09:00 da tekshiradi: agar bugun admin belgilagan sana bo'lsa, avtomatik eslatma yuboradi."""
    enabled = await db.get_setting("auto_payment_reminder", "true")
    if enabled != "true":
        return

    day_str = await db.get_setting(
        "auto_payment_reminder_day", str(settings.auto_payment_reminder_day)
    )
    try:
        target_day = int(day_str)
    except ValueError:
        target_day = settings.auto_payment_reminder_day

    if today_tashkent().day != target_day:
        return

    result = await send_monthly_payment_reminders(force=False)
    summary = (
        f"🔔 <b>Avtomatik oylik to'lov eslatmasi ({result['month_key']})</b>\n\n"
        f"✅ Yuborildi: {result['sent']} ta\n"
        f"⏳ Botga ulanmagan: {result['unlinked']} ta\n"
        f"⚠️ Xatolik: {result['failed']} ta"
    )
    for admin_id in await db.get_all_admin_ids():
        await safe_send_message(bot, admin_id, summary)


def start_scheduler() -> None:
    if scheduler.running:
        return
    # Har kuni 09:00 (Toshkent vaqti) da admin tanlagan sanani tekshiradi
    scheduler.add_job(
        _daily_check_payment_job,
        trigger=CronTrigger(hour=9, minute=0, timezone=TASHKENT_TZ),
        id="monthly_payment_reminder",
        replace_existing=True,
    )
    scheduler.start()


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
