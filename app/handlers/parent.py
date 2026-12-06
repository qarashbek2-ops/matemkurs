from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardRemove,
)

from app.bot import bot
from app.database import db
from app.handlers.student import cancel_keyboard
from app.utils import ATTENDANCE_LABELS, HOMEWORK_LABELS, esc, safe_send_message

router = Router()


class ParentRequest(StatesGroup):
    waiting_child_name = State()


@router.callback_query(F.data == "role:parent")
async def start_parent_request(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    user = callback.from_user
    await db.upsert_bot_user(user.id, user.username or "", user.full_name or "")
    await state.set_state(ParentRequest.waiting_child_name)
    await callback.message.answer(
        "👨‍👩‍👧 <b>Ota-ona sifatida ulanish</b>\n\n"
        "Farzandingizning <b>ism va familiyasini</b> yozib yuboring "
        "(telefon raqam mos kelishi shart emas — o'qituvchi/admin o'zi biriktirib beradi):",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(ParentRequest.waiting_child_name)
async def process_parent_request(message: Message, state: FSMContext) -> None:
    child_name = (message.text or "").strip()
    if len(child_name) < 2:
        await message.answer("⚠️ Iltimos, farzandingizning ism-familiyasini yozing.")
        return

    user = message.from_user
    await db.upsert_bot_user(user.id, user.username or "", user.full_name or "")
    await state.clear()

    await message.answer(
        "✅ <b>So'rovingiz o'qituvchi (admin) ga yuborildi!</b>\n\n"
        "Admin sizni farzandingizga biriktirishi bilan botdan tasdiq xabari keladi "
        "va kunlik hisobotlar avtomatik yuborila boshlaydi.",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )

    # Adminlarga darhol xabar + farzandni tanlab 1 bosishda biriktirish tugmasi
    uname = f"@{user.username}" if user.username else "username yo'q"
    admin_text = (
        "👨‍👩‍👧 <b>Yangi ota-ona ulanish so'rovi!</b>\n\n"
        f"👤 <b>Ota-ona:</b> {esc(user.full_name)} ({esc(uname)})\n"
        f"🆔 <b>ID:</b> <code>{user.id}</code>\n"
        f"🎓 <b>Farzandi:</b> {esc(child_name)}\n\n"
        "Qaysi o'quvchiga biriktirasiz?"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔗 O'quvchini tanlab biriktirish",
                    callback_data=f"pbind_choose:{user.id}:0",
                )
            ]
        ]
    )
    for admin_id in await db.get_all_admin_ids():
        await safe_send_message(bot, admin_id, admin_text, reply_markup=kb)


@router.message(F.text == "📊 Farzandimning oxirgi hisobotlari")
async def show_parent_reports(message: Message) -> None:
    children = await db.get_children_of_parent(message.from_user.id)
    if not children:
        await message.answer(
            "Sizga hali farzand biriktirilmagan. /start bosib adminga ulanish so'rovini yuboring."
        )
        return

    parts = []
    for child in children:
        logs = await db.get_recent_logs_for_student(child["id"], limit=5)
        header = f"👤 <b>{esc(child['full_name'])}</b> ({esc(child['grade'])}, {esc(child['group_name'])})"
        if not logs:
            parts.append(f"{header}\n   <i>Hali kunlik hisobotlar kiritilmagan.</i>")
            continue
        lines = [header]
        for lg in logs:
            d_str = lg["log_date"].strftime("%d.%m.%Y")
            att = ATTENDANCE_LABELS.get(lg["attendance"], lg["attendance"])
            hw = HOMEWORK_LABELS.get(lg["homework"], lg["homework"])
            note = f" — <i>{esc(lg['note'])}</i>" if lg.get("note") else ""
            lines.append(f"• <b>{d_str}</b>: {att} | {hw}{note}")
        parts.append("\n".join(lines))

    await message.answer("\n\n".join(parts), parse_mode="HTML")
