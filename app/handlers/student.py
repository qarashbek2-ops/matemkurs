from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from app.bot import bot
from app.database import db
from app.handlers.common import parent_menu_keyboard
from app.utils import (
    MATH_LEVEL_LABELS,
    esc,
    normalize_uz_phone,
    safe_send_message,
)

router = Router()


class StudentReg(StatesGroup):
    full_name = State()
    student_phone = State()
    parent_phone = State()
    grade = State()
    math_level = State()
    confirm = State()


def phone_request_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Telefon raqamimni yuborish", request_contact=True)],
            [KeyboardButton(text="❌ Bekor qilish")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Bekor qilish")]],
        resize_keyboard=True,
    )


def grade_keyboard(prefix: str = "grade") -> InlineKeyboardMarkup:
    rows, row = [], []
    for g in range(1, 12):
        row.append(InlineKeyboardButton(text=f"{g}-sinf", callback_data=f"{prefix}:{g}-sinf"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append(
        [InlineKeyboardButton(text="🎓 Abituriyent / Talaba", callback_data=f"{prefix}:Abituriyent")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def math_level_keyboard(prefix: str = "level") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🟢 Noldan boshlayman", callback_data=f"{prefix}:zero")],
            [
                InlineKeyboardButton(
                    text="🟡 Boshlang'ich (asosiy amallar)", callback_data=f"{prefix}:beginner"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🟠 O'rta (maktab dasturi)", callback_data=f"{prefix}:intermediate"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔵 Yuqori (DTM / Olimpiada)", callback_data=f"{prefix}:advanced"
                )
            ],
        ]
    )


@router.callback_query(F.data == "role:student")
async def start_student_registration(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(StudentReg.full_name)
    await callback.message.answer(
        "📝 <b>Yangi o'quvchi (farzand) ro'yxatdan o'tishi</b>\n\n"
        "1/5. O'quvchining <b>ism va familiyasini</b> to'liq yozing:\n"
        "<i>(Masalan: Azizbek Karimov)</i>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(F.text == "➕ Yana farzand qo'shish")
async def start_additional_child_registration(message: Message, state: FSMContext) -> None:
    await state.set_state(StudentReg.full_name)
    await message.answer(
        "➕ <b>Yana bir farzandni ro'yxatdan o'tkazish</b>\n\n"
        "1/5. Farzandingizning <b>ism va familiyasini</b> to'liq yozing:\n"
        "<i>(Masalan: Madina Karimova)</i>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(StudentReg.full_name)
async def process_full_name(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if len(text) < 4 or len(text.split()) < 2:
        await message.answer(
            "⚠️ Iltimos, <b>ism va familiyani</b> to'liq kiriting (masalan: <i>Madina Rustamova</i>).",
            parse_mode="HTML",
        )
        return

    await state.update_data(full_name=text)
    await state.set_state(StudentReg.student_phone)
    await message.answer(
        "2/5. <b>O'quvchining telefon raqamini</b> yuboring.\n"
        "Pastdagi tugmani bosing yoki qo'lda yozing (<code>+998901234567</code>):",
        parse_mode="HTML",
        reply_markup=phone_request_keyboard(),
    )


@router.message(StudentReg.student_phone)
async def process_student_phone(message: Message, state: FSMContext) -> None:
    raw = message.contact.phone_number if message.contact else (message.text or "")
    phone = normalize_uz_phone(raw)
    if not phone:
        await message.answer(
            "⚠️ Raqam noto'g'ri formatda. Masalan: <code>+998901234567</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(student_phone=phone)
    await state.set_state(StudentReg.parent_phone)
    await message.answer(
        "3/5. <b>Ota-onasining telefon raqamini</b> yozing:\n"
        "<i>(Masalan: +998901234567)</i>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(StudentReg.parent_phone)
async def process_parent_phone(message: Message, state: FSMContext) -> None:
    raw = message.contact.phone_number if message.contact else (message.text or "")
    phone = normalize_uz_phone(raw)
    if not phone:
        await message.answer(
            "⚠️ Ota-ona telefon raqami noto'g'ri. Masalan: <code>+998901234567</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(parent_phone=phone)
    await state.set_state(StudentReg.grade)
    await message.answer(
        "4/5. <b>Nechanchi sinfda o'qiydi?</b>",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer("Sinfni tanlang:", reply_markup=grade_keyboard())


@router.callback_query(StudentReg.grade, F.data.startswith("grade:"))
async def process_grade(callback: CallbackQuery, state: FSMContext) -> None:
    grade = callback.data.split(":", 1)[1]
    await state.update_data(grade=grade)
    await state.set_state(StudentReg.math_level)
    await callback.answer()
    await callback.message.edit_text(
        f"✅ Sinf: <b>{esc(grade)}</b>\n\n"
        "5/5. <b>Matematikadan bilim darajasi qanday?</b>\n"
        "Noldan boshlashi kerakmi yoki ma'lum darajasi bormi?",
        parse_mode="HTML",
        reply_markup=math_level_keyboard(),
    )


@router.callback_query(StudentReg.math_level, F.data.startswith("level:"))
async def process_math_level(callback: CallbackQuery, state: FSMContext) -> None:
    level = callback.data.split(":", 1)[1]
    await state.update_data(math_level=level)
    data = await state.get_data()
    await state.set_state(StudentReg.confirm)
    await callback.answer()

    level_label = MATH_LEVEL_LABELS.get(level, level)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Tasdiqlash va yuborish", callback_data="reg:submit")],
            [InlineKeyboardButton(text="🔄 Qaytadan kiritish", callback_data="reg:restart")],
        ]
    )
    await callback.message.edit_text(
        "📋 <b>Ma'lumotlarni tekshiring:</b>\n\n"
        f"👤 <b>Ism-familiya:</b> {esc(data['full_name'])}\n"
        f"📱 <b>Telefon:</b> <code>{esc(data['student_phone'])}</code>\n"
        f"👨‍👩‍👧 <b>Ota-ona raqami:</b> <code>{esc(data['parent_phone'])}</code>\n"
        f"🏫 <b>Sinf:</b> {esc(data['grade'])}\n"
        f"📐 <b>Matematika darajasi:</b> {esc(level_label)}\n\n"
        "Hammasi to'g'ri bo'lsa, tasdiqlang:",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(StudentReg.confirm, F.data == "reg:restart")
async def restart_registration(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(StudentReg.full_name)
    await callback.message.edit_text("🔄 Ro'yxatdan o'tish qaytadan boshlandi.")
    await callback.message.answer(
        "1/5. <b>Ism va familiyani</b> to'liq yozing:",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(StudentReg.confirm, F.data == "reg:submit")
async def submit_registration(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    await callback.answer("Arizangiz yuborildi!")

    student = await db.create_or_update_student_registration(
        student_telegram_id=callback.from_user.id,
        full_name=data["full_name"],
        student_phone=data["student_phone"],
        parent_phone=data["parent_phone"],
        grade=data["grade"],
        math_level=data["math_level"],
    )

    await callback.message.edit_text(
        f"🎉 <b>{esc(student['full_name'])}</b> bo'yicha arizangiz qabul qilindi!\n\n"
        "⏳ O'qituvchi (admin) ma'lumotlarni tekshirib tasdiqlagach, sizga xabar keladi.",
        parse_mode="HTML",
    )
    await callback.message.answer(
        "Farzandlaringiz holati va statistikasini pastdagi <b>👨‍👩‍👧 Farzandlarim</b> tugmasi orqali kuzatishingiz mumkin:",
        parse_mode="HTML",
        reply_markup=parent_menu_keyboard(),
    )

    level_label = MATH_LEVEL_LABELS.get(student["math_level"], student["math_level"])
    admin_text = (
        "🆕 <b>Yangi o'quvchi ro'yxatdan o'tdi!</b>\n\n"
        f"👤 <b>Ism-familiya:</b> {esc(student['full_name'])}\n"
        f"📱 <b>Telefon:</b> <code>{esc(student['student_phone'])}</code>\n"
        f"👨‍👩‍👧 <b>Ota-ona raqami:</b> <code>{esc(student['parent_phone'])}</code>\n"
        f"🏫 <b>Sinf:</b> {esc(student['grade'])}\n"
        f"📐 <b>Daraja:</b> {esc(level_label)}\n\n"
        "Tekshirib tasdiqlaysizmi?"
    )
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Tasdiqlash", callback_data=f"adm_approve:{student['id']}"
                ),
                InlineKeyboardButton(
                    text="❌ Rad etish", callback_data=f"adm_reject:{student['id']}"
                ),
            ]
        ]
    )
    for admin_id in await db.get_all_admin_ids():
        await safe_send_message(bot, admin_id, admin_text, reply_markup=admin_kb)
