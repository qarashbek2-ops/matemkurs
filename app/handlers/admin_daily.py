from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.bot import bot
from app.database import db
from app.handlers.common import admin_main_keyboard
from app.handlers.student import cancel_keyboard
from app.utils import (
    ATTENDANCE_LABELS,
    HOMEWORK_LABELS,
    build_daily_parent_message,
    esc,
    safe_send_message,
    today_tashkent,
)

router = Router()

DAILY_PAGE_SIZE = 8


class DailyNoteState(StatesGroup):
    waiting_note = State()


async def _render_daily_list(page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    today = today_tashkent()
    rows = await db.get_daily_logs_for_date(today)
    if not rows:
        return (
            "📅 Hozircha tasdiqlangan o'quvchilar yo'q.",
            InlineKeyboardMarkup(inline_keyboard=[]),
        )

    total = len(rows)
    total_pages = max(1, (total + DAILY_PAGE_SIZE - 1) // DAILY_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = rows[page * DAILY_PAGE_SIZE : (page + 1) * DAILY_PAGE_SIZE]

    buttons = []
    for r in chunk:
        if r["notified_at"]:
            icon = "📨"
        elif r["log_id"]:
            icon = "📝"
        else:
            icon = "⬜"
        buttons.append(
            [
                InlineKeyboardButton(
                    text=f"{icon} {r['full_name']} ({r['group_name']})",
                    callback_data=f"daily_pick:{r['student_id']}:{page}",
                )
            ]
        )

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"daily_page:{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"daily_page:{page + 1}"))
    if nav:
        buttons.append(nav)

    text = (
        f"📅 <b>Bugungi davomat va uyga vazifa ({today.strftime('%d.%m.%Y')})</b>\n"
        "<i>⬜ = belgilanmagan | 📝 = saqlangan | 📨 = ota-onaga yuborilgan\n"
        "O'quvchini tanlang:</i>"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(F.text == "📅 Kunlik davomat")
async def show_daily_menu(message: Message, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(message.from_user.id):
        return
    await state.clear()
    text, kb = await _render_daily_list(0)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("daily_page:"))
async def cb_daily_page(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    page = int(callback.data.split(":", 1)[1])
    text, kb = await _render_daily_list(page)
    await callback.answer()
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("daily_pick:"))
async def cb_daily_pick_student(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    _, sid_str, page_str = callback.data.split(":")
    sid = int(sid_str)
    s = await db.get_student_by_id(sid)
    if not s:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Keldi", callback_data=f"daily_att:{sid}:present:{page_str}"),
                InlineKeyboardButton(text="⏰ Kechikdi", callback_data=f"daily_att:{sid}:late:{page_str}"),
                InlineKeyboardButton(text="❌ Kelmadi", callback_data=f"daily_att:{sid}:absent:{page_str}"),
            ],
            [InlineKeyboardButton(text="⬅️ Ro'yxatga qaytish", callback_data=f"daily_page:{page_str}")],
        ]
    )
    await callback.answer()
    await callback.message.edit_text(
        f"👤 <b>{esc(s['full_name'])}</b> ({esc(s['grade'])})\n\n"
        "1-qadam: <b>Bugun darsga keldimi?</b>",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("daily_att:"))
async def cb_daily_attendance(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    _, sid_str, att, page_str = callback.data.split(":")
    sid = int(sid_str)
    s = await db.get_student_by_id(sid)
    if not s:
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📘 Bajardi", callback_data=f"daily_hw:{sid}:{att}:done:{page_str}"
                ),
                InlineKeyboardButton(
                    text="📙 Qisman", callback_data=f"daily_hw:{sid}:{att}:partial:{page_str}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📕 Bajarmadi", callback_data=f"daily_hw:{sid}:{att}:not_done:{page_str}"
                ),
                InlineKeyboardButton(
                    text="➖ Tekshirilmadi", callback_data=f"daily_hw:{sid}:{att}:none:{page_str}"
                ),
            ],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"daily_pick:{sid}:{page_str}")],
        ]
    )
    await callback.answer()
    await callback.message.edit_text(
        f"👤 <b>{esc(s['full_name'])}</b>\n"
        f"📌 Davomat: <b>{ATTENDANCE_LABELS.get(att, att)}</b>\n\n"
        "2-qadam: <b>Uyga vazifa holati qanday?</b>",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("daily_hw:"))
async def cb_daily_homework(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    _, sid_str, att, hw, page_str = callback.data.split(":")
    sid = int(sid_str)
    s = await db.get_student_by_id(sid)
    if not s:
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📨 Tasdiqlash va Ota-onaga yuborish",
                    callback_data=f"daily_send:{sid}:{att}:{hw}:{page_str}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="💬 Izoh qo'shib yuborish",
                    callback_data=f"daily_note:{sid}:{att}:{hw}:{page_str}",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"daily_att:{sid}:{att}:{page_str}")],
        ]
    )
    await callback.answer()
    await callback.message.edit_text(
        f"👤 <b>{esc(s['full_name'])}</b>\n"
        f"📌 Davomat: <b>{ATTENDANCE_LABELS.get(att, att)}</b>\n"
        f"📝 Uyga vazifa: <b>{HOMEWORK_LABELS.get(hw, hw)}</b>\n\n"
        "Tasdiqlab ota-onasiga yuborasizmi?",
        parse_mode="HTML",
        reply_markup=kb,
    )


async def _finalize_daily(student_id: int, att: str, hw: str, note: str) -> str:
    today = today_tashkent()
    await db.upsert_daily_log(student_id, today, att, hw, note)
    s = await db.get_student_by_id(student_id)
    if not s:
        return "⚠️ O'quvchi topilmadi."

    target_tg = s["parent_telegram_id"] or s["student_telegram_id"]
    if not target_tg:
        return (
            f"💾 <b>{esc(s['full_name'])}</b> uchun saqlandi, lekin hali botga ulanmagan "
            f"(<code>{esc(s['parent_phone'])}</code>)."
        )

    msg = build_daily_parent_message(s["full_name"], today, att, hw, note)
    ok, detail = await safe_send_message(bot, target_tg, msg)
    await db.log_notification(
        student_id=student_id,
        recipient_telegram_id=target_tg,
        notif_type="daily",
        status="sent" if ok else "failed",
        detail=detail,
    )
    if ok:
        await db.mark_daily_log_notified(student_id, today)
        return f"✅ <b>{esc(s['full_name'])}</b> — saqlandi va ota-onasiga xabar yuborildi!"
    return f"⚠️ Saqlandi, lekin ota-onaga yuborishda xatolik: {esc(detail)}"


@router.callback_query(F.data.startswith("daily_send:"))
async def cb_daily_send_now(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    _, sid_str, att, hw, page_str = callback.data.split(":")
    status_msg = await _finalize_daily(int(sid_str), att, hw, "")
    await callback.answer("Bajarildi!")
    list_text, list_kb = await _render_daily_list(int(page_str))
    await callback.message.edit_text(
        f"{status_msg}\n\n{list_text}",
        parse_mode="HTML",
        reply_markup=list_kb,
    )


@router.callback_query(F.data.startswith("daily_note:"))
async def cb_daily_note_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    _, sid_str, att, hw, page_str = callback.data.split(":")
    await callback.answer()
    await state.set_state(DailyNoteState.waiting_note)
    await state.update_data(
        student_id=int(sid_str), att=att, hw=hw, page=int(page_str)
    )
    await callback.message.answer(
        "💬 O'qituvchi izohini yozing (masalan: <i>Mavzuni a'lo tushundi, 5 baho</i>):",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(DailyNoteState.waiting_note)
async def process_daily_note(message: Message, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(message.from_user.id):
        return
    data = await state.get_data()
    note = (message.text or "").strip()
    await state.clear()
    status_msg = await _finalize_daily(data["student_id"], data["att"], data["hw"], note)
    await message.answer(status_msg, parse_mode="HTML", reply_markup=admin_main_keyboard())
    list_text, list_kb = await _render_daily_list(data["page"])
    await message.answer(list_text, parse_mode="HTML", reply_markup=list_kb)
