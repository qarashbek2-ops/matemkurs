from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from app.database import db
from app.handlers.common import parent_menu_keyboard
from app.utils import ATTENDANCE_LABELS, HOMEWORK_LABELS, esc, normalize_uz_phone

router = Router()


class ParentLink(StatesGroup):
    waiting_phone = State()


def parent_phone_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Telefon raqamimni yuborish", request_contact=True)],
            [KeyboardButton(text="❌ Bekor qilish")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


@router.callback_query(F.data == "role:parent")
async def start_parent_link(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(ParentLink.waiting_phone)
    await callback.message.answer(
        "👨‍👩‍👧 <b>Ota-ona sifatida ulanish</b>\n\n"
        "Farzandingiz ro'yxatdan o'tayotganda kiritgan telefon raqamingizni yuboring.\n"
        "Pastdagi <b>📱 Telefon raqamimni yuborish</b> tugmasini bosing yoki raqamni yozing "
        "(<code>+998901234567</code>):",
        parse_mode="HTML",
        reply_markup=parent_phone_keyboard(),
    )


@router.message(F.text == "🔄 Yana farzand ulash (telefon raqam bilan)")
async def relink_parent(message: Message, state: FSMContext) -> None:
    await state.set_state(ParentLink.waiting_phone)
    await message.answer(
        "📱 Farzandingiz ko'rsatgan telefon raqamingizni yuboring:",
        reply_markup=parent_phone_keyboard(),
    )


@router.message(ParentLink.waiting_phone)
async def process_parent_phone_link(message: Message, state: FSMContext) -> None:
    raw = message.contact.phone_number if message.contact else (message.text or "")
    phone = normalize_uz_phone(raw)
    if not phone:
        await message.answer(
            "⚠️ Raqam noto'g'ri formatda. Masalan: <code>+998901234567</code>",
            parse_mode="HTML",
        )
        return

    matched = await db.link_parent_by_phone(phone, message.from_user.id)
    await state.clear()

    if not matched:
        await message.answer(
            f"❌ <code>{esc(phone)}</code> raqami bo'yicha o'quvchi topilmadi.\n"
            "Avval farzandingiz ro'yxatdan o'tganiga ishonch hosil qiling yoki o'qituvchi bergan havolani bosing.",
            parse_mode="HTML",
            reply_markup=ReplyKeyboardRemove(),
        )
        return

    names = "\n".join(
        f"• <b>{esc(s['full_name'])}</b> ({esc(s['grade'])})" for s in matched
    )
    await message.answer(
        "✅ <b>Muvaffaqiyatli ulandingiz!</b>\n\n"
        f"Bog'langan farzand(lar):\n{names}\n\n"
        "Endi har kuni darsga kelgani, uyga vazifa holati va oylik to'lov eslatmalari shu botga keladi.",
        parse_mode="HTML",
        reply_markup=parent_menu_keyboard(),
    )


@router.message(F.text == "📊 Farzandimning oxirgi hisobotlari")
async def show_parent_reports(message: Message) -> None:
    children = await db.get_children_of_parent(message.from_user.id)
    if not children:
        await message.answer("Sizga hali farzand bog'lanmagan. /start bosib ulaning.")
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
