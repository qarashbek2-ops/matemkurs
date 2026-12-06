import asyncio
import html
import logging
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter

from app.bot import bot_meta
from app.config import settings

logger = logging.getLogger(__name__)

TASHKENT_TZ = ZoneInfo(settings.timezone)

UZ_MONTHS = {
    1: "Yanvar",
    2: "Fevral",
    3: "Mart",
    4: "Aprel",
    5: "May",
    6: "Iyun",
    7: "Iyul",
    8: "Avgust",
    9: "Sentabr",
    10: "Oktabr",
    11: "Noyabr",
    12: "Dekabr",
}

MATH_LEVEL_LABELS = {
    "zero": "🟢 Noldan boshlayman",
    "beginner": "🟡 Boshlang'ich (asosiy amallar)",
    "intermediate": "🟠 O'rta (maktab dasturi)",
    "advanced": "🔵 Yuqori (DTM / Olimpiada)",
}

ATTENDANCE_LABELS = {
    "present": "✅ Kursga keldi",
    "late": "⏰ Kechikib keldi",
    "absent": "❌ Kursga kelmadi",
}

HOMEWORK_LABELS = {
    "done": "📘 Uyga vazifani bajardi",
    "partial": "📙 Qisman bajardi",
    "not_done": "📕 Bajarmadi",
    "none": "➖ Vazifa tekshirilmadi",
}


def today_tashkent() -> date:
    return datetime.now(TASHKENT_TZ).date()


def current_month_key() -> str:
    d = today_tashkent()
    return f"{d.year}-{d.month:02d}"


def format_month_uz(month_key: str) -> str:
    try:
        y_str, m_str = month_key.split("-")
        return f"{UZ_MONTHS.get(int(m_str), m_str)} {y_str}"
    except Exception:
        return month_key


def format_sum(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " so'm"


def normalize_uz_phone(raw: str) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw.strip())
    if len(digits) == 9:
        digits = "998" + digits
    elif len(digits) == 12 and digits.startswith("998"):
        pass
    elif len(digits) == 10 and digits.startswith("0"):
        digits = "998" + digits[1:]
    else:
        return None
    return f"+{digits}" if len(digits) == 12 and digits.startswith("998") else None


def esc(text: str | None) -> str:
    return html.escape(str(text or ""))


def build_parent_invite_link(token: str) -> str:
    username = bot_meta.get("username") or ""
    return f"https://t.me/{username}?start=parent_{token}" if username else ""


async def safe_send_message(
    bot: Bot,
    chat_id: int,
    text: str,
    reply_markup=None,
) -> tuple[bool, str]:
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            reply_markup=reply_markup,
        )
        return True, "ok"
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after + 0.5)
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return True, "ok_after_retry"
        except Exception as inner_e:
            return False, str(inner_e)
    except TelegramForbiddenError:
        return False, "blocked"
    except TelegramBadRequest as e:
        return False, f"bad_request: {e}"
    except Exception as e:
        logger.exception("Xabar yuborishda kutilmagan xato (%s)", chat_id)
        return False, str(e)


async def safe_copy_message(
    bot: Bot,
    chat_id: int,
    from_chat_id: int,
    message_id: int,
) -> tuple[bool, str]:
    try:
        await bot.copy_message(
            chat_id=chat_id,
            from_chat_id=from_chat_id,
            message_id=message_id,
        )
        return True, "ok"
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after + 0.5)
        try:
            await bot.copy_message(
                chat_id=chat_id,
                from_chat_id=from_chat_id,
                message_id=message_id,
            )
            return True, "ok_after_retry"
        except Exception as inner_e:
            return False, str(inner_e)
    except TelegramForbiddenError:
        return False, "blocked"
    except TelegramBadRequest as e:
        return False, f"bad_request: {e}"
    except Exception as e:
        return False, str(e)


def build_daily_parent_message(
    student_name: str,
    log_date: date,
    attendance: str,
    homework: str,
    note: str | None = None,
) -> str:
    att_text = ATTENDANCE_LABELS.get(attendance, attendance)
    hw_text = HOMEWORK_LABELS.get(homework, homework)
    date_str = log_date.strftime("%d.%m.%Y")

    lines = [
        f"🏫 <b>{esc(settings.center_name)}</b>",
        f"📅 <b>Kunlik hisobot ({date_str})</b>",
        "",
        f"👤 <b>O'quvchi:</b> {esc(student_name)}",
        f"📌 <b>Davomat:</b> {att_text}",
        f"📝 <b>Uyga vazifa:</b> {hw_text}",
    ]
    if note and note.strip():
        lines.append(f"💬 <b>O'qituvchi izohi:</b> {esc(note.strip())}")
    lines.append("")
    lines.append("Hurmat bilan, o'qituvchingiz.")
    return "\n".join(lines)


def build_payment_reminder_message(
    student_name: str,
    month_key: str,
    amount: int,
    custom_note: str | None = None,
) -> str:
    month_label = format_month_uz(month_key)
    lines = [
        f"💳 <b>{esc(settings.center_name)} — Oylik to'lov eslatmasi</b>",
        "",
        "Assalomu alaykum!",
        f"👤 <b>O'quvchi:</b> {esc(student_name)}",
        f"🗓 <b>Oy:</b> {esc(month_label)}",
        f"💰 <b>To'lov summasi:</b> {format_sum(amount)}",
        "",
        "Iltimos, oy oxirigacha oylik kurs to'lovini amalga oshirishni unutmang.",
    ]
    if custom_note and custom_note.strip():
        lines.append(f"ℹ️ <b>Qo'shimcha:</b> {esc(custom_note.strip())}")
    lines.append("")
    lines.append("Agar to'lovni allaqachon amalga oshirgan bo'lsangiz, o'qituvchiga xabar bering. Rahmat!")
    return "\n".join(lines)
