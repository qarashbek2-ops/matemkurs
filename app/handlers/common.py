from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from app.config import settings
from app.database import db
from app.utils import (
    MATH_LEVEL_LABELS,
    build_parent_invite_link,
    esc,
)

router = Router()


def admin_main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⏳ Yangi arizalar"), KeyboardButton(text="📅 Kunlik davomat")],
            [KeyboardButton(text="👥 O'quvchilar"), KeyboardButton(text="➕ O'quvchi qo'shish")],
            [KeyboardButton(text="💳 Oylik to'lovlar"), KeyboardButton(text="📢 Xabarnoma / Reklama")],
            [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="🚪 Chiqish")],
        ],
        resize_keyboard=True,
    )


def role_selection_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎓 Men yangi o'quvchiman (Ro'yxatdan o'tish)",
                    callback_data="role:student",
                )
            ],
            [
                InlineKeyboardButton(
                    text="👨‍👩‍👧 Men ota-onaman (Farzandimni ulash)",
                    callback_data="role:parent",
                )
            ],
        ]
    )


def parent_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Farzandimning oxirgi hisobotlari")],
            [KeyboardButton(text="🔄 Yana farzand ulash (telefon raqam bilan)")],
            [KeyboardButton(text="ℹ️ Bot haqida")],
        ],
        resize_keyboard=True,
    )


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    args = (command.args or "").strip()

    # 1) Ota-ona maxsus taklif havolasi orqali kirgan bo'lsa
    if args.startswith("parent_"):
        token = args[len("parent_") :].strip()
        student = await db.link_parent_by_token(token, user.id)
        if student:
            await message.answer(
                f"✅ <b>Muvaffaqiyatli ulandingiz!</b>\n\n"
                f"Endi <b>{esc(student['full_name'])}</b> ({esc(student['grade'])}) ning "
                f"kunlik davomati, uyga vazifalari va oylik to'lov eslatmalari shu botga kelib turadi.",
                parse_mode="HTML",
                reply_markup=parent_menu_keyboard(),
            )
            return
        await message.answer(
            "⚠️ Taklif havolasi eskirgan yoki noto'g'ri.\n"
            "Quyidagi tugma orqali telefon raqamingiz bilan ulaning:",
            reply_markup=role_selection_keyboard(),
        )
        return

    # 2) Parol bilan kirgan faol admin
    if await db.is_logged_in_admin(user.id):
        stats = await db.get_dashboard_stats()
        await message.answer(
            f"🛠 <b>{esc(settings.center_name)} — Admin Paneli</b>\n\n"
            f"👋 Xush kelibsiz, <b>{esc(user.full_name)}</b>!\n"
            f"👥 Tasdiqlangan o'quvchilar: <b>{stats['total_approved']}</b>\n"
            f"⏳ Yangi arizalar: <b>{stats['pending_count']}</b>\n"
            f"👨‍👩‍👧 Ulangan ota-onalar: <b>{stats['parents_linked']}</b>\n"
            f"💳 Joriy oyda to'lamaganlar: <b>{stats['unpaid_this_month']}</b>\n\n"
            f"Quyidagi menyudan kerakli bo'limni tanlang:\n"
            f"<i>Yaratuvchi: {esc(settings.creator_name)} ({esc(settings.creator_username)})</i>",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        return

    # 3) Allaqachon ulangan ota-ona
    children = await db.get_children_of_parent(user.id)
    if children:
        names = ", ".join(f"<b>{esc(c['full_name'])}</b>" for c in children)
        await message.answer(
            f"👋 Assalomu alaykum! Siz <b>{esc(settings.center_name)}</b> botida "
            f"ota-ona sifatida ulangansiz.\n\n"
            f"👨‍👩‍👧 Farzand(lar): {names}\n"
            f"Kunlik davomat, uyga vazifa va oylik to'lov xabarnomalari avtomatik kelib turadi.",
            parse_mode="HTML",
            reply_markup=parent_menu_keyboard(),
        )
        return

    # 4) Allaqachon ro'yxatdan o'tgan o'quvchi
    student = await db.get_student_by_telegram_id(user.id)
    if student:
        status_map = {
            "pending": "⏳ Arizangiz o'qituvchi (admin) tasdig'ini kutmoqda.",
            "approved": f"✅ Siz kursga tasdiqlangansiz! Guruh: <b>{esc(student['group_name'])}</b>",
            "rejected": "❌ Arizangiz rad etilgan. Qaytadan ro'yxatdan o'tishingiz mumkin.",
        }
        invite_link = build_parent_invite_link(student["parent_link_token"])
        parent_status = (
            "✅ Ota-onangiz botga ulangan."
            if student["parent_telegram_id"]
            else (
                "⏳ Ota-onangiz hali botga ulanmagan.\n"
                f"Quyidagi havolani ota-onangizga yuboring (1 klikda ulanadi):\n{invite_link}"
                if invite_link
                else "⏳ Ota-onangiz botga kirib, telefon raqamini yuborishi kerak."
            )
        )
        level_label = MATH_LEVEL_LABELS.get(student["math_level"], student["math_level"])
        kb = None
        if student["status"] == "rejected":
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔄 Qaytadan ro'yxatdan o'tish",
                            callback_data="role:student",
                        )
                    ]
                ]
            )
        await message.answer(
            f"👋 Salom, <b>{esc(student['full_name'])}</b>!\n\n"
            f"📌 Holat: {status_map.get(student['status'], student['status'])}\n"
            f"🏫 Sinf: {esc(student['grade'])}\n"
            f"📐 Daraja: {esc(level_label)}\n\n"
            f"{parent_status}",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    # 5) Yangi foydalanuvchi
    await message.answer(
        f"👋 Assalomu alaykum! <b>{esc(settings.center_name)}</b> rasmiy botiga xush kelibsiz.\n\n"
        f"Davom etish uchun kim ekanligingizni tanlang:\n\n"
        f"<i>👨‍💻 Yaratuvchi: {esc(settings.creator_name)} ({esc(settings.creator_username)})</i>",
        parse_mode="HTML",
        reply_markup=role_selection_keyboard(),
    )


@router.message(Command("about"))
@router.message(F.text == "ℹ️ Bot haqida")
async def cmd_about(message: Message) -> None:
    await message.answer(
        f"🏫 <b>{esc(settings.center_name)}</b> rasmiy Telegram boti\n\n"
        f"📌 Vazifalari:\n"
        f"• Yangi o'quvchilarni ro'yxatdan o'tkazish va tasdiqlash\n"
        f"• Ota-onalarga kunlik davomat va uyga vazifa hisobotlarini yuborish\n"
        f"• Oylik to'lov eslatmalari va markaz xabarnomalarini yetkazish\n\n"
        f"👨‍💻 <b>Bot yaratuvchisi:</b> {esc(settings.creator_name)} ({esc(settings.creator_username)})",
        parse_mode="HTML",
    )


@router.message(Command("cancel"))
@router.message(F.text.in_({"❌ Bekor qilish", "bekor qilish"}))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    is_adm = await db.is_logged_in_admin(message.from_user.id)
    kb = admin_main_keyboard() if is_adm else ReplyKeyboardRemove()
    await message.answer("❌ Amal bekor qilindi.", reply_markup=kb)
