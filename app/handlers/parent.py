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
from app.utils import (
    ATTENDANCE_LABELS,
    HOMEWORK_LABELS,
    MATH_LEVEL_LABELS,
    esc,
    safe_send_message,
)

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
        "Farzandingiz (yoki farzandlaringiz) ning <b>ism va familiyasini</b> yozib yuboring — "
        "o'qituvchi (admin) sizni farzandlaringizga biriktirib beradi:",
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

    uname = f"@{user.username}" if user.username else "username yo'q"
    admin_text = (
        "👨‍👩‍👧 <b>Yangi ota-ona ulanish so'rovi!</b>\n\n"
        f"👤 <b>Ota-ona:</b> {esc(user.full_name)} ({esc(uname)})\n"
        f"🆔 <b>ID:</b> <code>{user.id}</code>\n"
        f"🎓 <b>Farzand(lar)i:</b> {esc(child_name)}\n\n"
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


# ==================== FARZANDLARIM VA STATISTIKA BO'LIMI ====================
async def _render_my_children(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    children = await db.get_children_of_parent(user_id)
    if not children:
        return (
            "Sizga hali farzand biriktirilmagan.\n"
            "Yangi farzand qo'shish uchun <b>➕ Yana farzand qo'shish</b> tugmasini bosing yoki /start yuboring.",
            InlineKeyboardMarkup(inline_keyboard=[]),
        )

    status_icons = {"approved": "✅", "pending": "⏳", "rejected": "❌"}
    rows = [
        [
            InlineKeyboardButton(
                text=f"{status_icons.get(c['status'], '•')} {c['full_name']} ({c['grade']})",
                callback_data=f"mychild_view:{c['id']}",
            )
        ]
        for c in children
    ]
    text = (
        f"👨‍👩‍👧 <b>Farzandlarim ({len(children)} ta)</b>\n\n"
        "<i>Davomat va uyga vazifa statistikasini ko'rish uchun farzandingizni tanlang:</i>"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text.in_({"👨‍👩‍👧 Farzandlarim", "📊 Farzandimning oxirgi hisobotlari"}))
async def show_my_children_menu(message: Message) -> None:
    text, kb = await _render_my_children(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "mychild_list")
async def cb_my_children_list(callback: CallbackQuery) -> None:
    text, kb = await _render_my_children(callback.from_user.id)
    await callback.answer()
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("mychild_view:"))
async def cb_my_child_stats(callback: CallbackQuery) -> None:
    sid = int(callback.data.split(":", 1)[1])
    user_id = callback.from_user.id
    child = await db.get_student_by_id(sid)

    if not child or (
        child["parent_telegram_id"] != user_id and child["student_telegram_id"] != user_id
    ):
        await callback.answer("⛔ Ma'lumot topilmadi", show_alert=True)
        return

    status_map = {
        "approved": "✅ Tasdiqlangan",
        "pending": "⏳ Admin tasdig'ini kutmoqda",
        "rejected": "❌ Rad etilgan",
    }
    level_label = MATH_LEVEL_LABELS.get(child["math_level"], child["math_level"])
    st = await db.get_student_stats(sid)
    recent = await db.get_recent_logs_for_student(sid, limit=5)

    total = st["total_lessons"] or 0
    attended = (st["present_cnt"] or 0) + (st["late_cnt"] or 0)
    att_pct = round(attended * 100 / total) if total > 0 else 0

    hw_checked = (st["hw_done"] or 0) + (st["hw_partial"] or 0) + (st["hw_not_done"] or 0)
    hw_done_pct = round((st["hw_done"] or 0) * 100 / hw_checked) if hw_checked > 0 else 0

    lines = [
        f"👤 <b>{esc(child['full_name'])}</b>",
        f"🏫 <b>Sinf:</b> {esc(child['grade'])} | 🏷 <b>Guruh:</b> {esc(child['group_name'])}",
        f"📐 <b>Daraja:</b> {esc(level_label)}",
        f"📌 <b>Holat:</b> {status_map.get(child['status'], child['status'])}",
        "",
    ]

    if total == 0:
        lines.append("📊 <i>Hali dars davomati va uyga vazifa statistikasi kiritilmagan.</i>")
    else:
        lines.extend(
            [
                f"📊 <b>Davomat statistikasi (jami {total} ta dars):</b>",
                f"• ✅ Keldi: <b>{st['present_cnt']}</b> ta",
                f"• ⏰ Kechikdi: <b>{st['late_cnt']}</b> ta",
                f"• ❌ Kelmadi: <b>{st['absent_cnt']}</b> ta",
                f"• 📈 Umumiy qatnashish: <b>{att_pct}%</b>",
                "",
                "📝 <b>Uyga vazifa statistikasi:</b>",
                f"• 📘 To'liq bajardi: <b>{st['hw_done']}</b> ta ({hw_done_pct}%)",
                f"• 📙 Qisman bajardi: <b>{st['hw_partial']}</b> ta",
                f"• 📕 Bajarmadi: <b>{st['hw_not_done']}</b> ta",
            ]
        )

    if recent:
        lines.append("")
        lines.append("📅 <b>Oxirgi 5 ta dars hisoboti:</b>")
        for lg in recent:
            d_str = lg["log_date"].strftime("%d.%m.%Y")
            att = ATTENDANCE_LABELS.get(lg["attendance"], lg["attendance"])
            hw = HOMEWORK_LABELS.get(lg["homework"], lg["homework"])
            note = f" — <i>{esc(lg['note'])}</i>" if lg.get("note") else ""
            lines.append(f"• <b>{d_str}</b>: {att} | {hw}{note}")

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Yangilash", callback_data=f"mychild_view:{sid}")],
            [InlineKeyboardButton(text="⬅️ Farzandlar ro'yxatiga qaytish", callback_data="mychild_list")],
        ]
    )
    await callback.answer()
    try:
        await callback.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass
