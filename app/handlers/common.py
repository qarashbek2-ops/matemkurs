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
from app.utils import esc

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
                    text="🎓 Yangi o'quvchi / farzand ro'yxatdan o'tkazish",
                    callback_data="role:student",
                )
            ],
            [
                InlineKeyboardButton(
                    text="👨‍👩‍👧 Men ota-onaman (Adminga ulanish so'rovi)",
                    callback_data="role:parent",
                )
            ],
        ]
    )


def parent_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👨‍👩‍👧 Farzandlarim")],
            [KeyboardButton(text="➕ Yana farzand qo'shish")],
            [KeyboardButton(text="ℹ️ Bot haqida")],
        ],
        resize_keyboard=True,
    )


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    args = (command.args or "").strip()

    await db.upsert_bot_user(user.id, user.username or "", user.full_name or "")

    # 1) Ota-ona havolasi faqat admin tasdiqlagan o'quvchilar uchun ishlaydi
    if args.startswith("parent_"):
        token = args[len("parent_") :].strip()
        student = await db.link_parent_by_token(token, user.id)
        if student:
            await message.answer(
                f"✅ <b>Muvaffaqiyatli ulandingiz!</b>\n\n"
                f"Endi <b>{esc(student['full_name'])}</b> ({esc(student['grade'])}) ning "
                f"kunlik davomati, uyga vazifalari va oylik to'lov eslatmalari shu botga kelib turadi.\n\n"
                f"Pastdagi <b>👨‍👩‍👧 Farzandlarim</b> bo'limidan istalgan vaqtda statistikani ko'rishingiz mumkin.",
                parse_mode="HTML",
                reply_markup=parent_menu_keyboard(),
            )
            return
        await message.answer(
            "⚠️ Havola yaroqsiz yoki o'quvchi hali admin tomonidan tasdiqlanmagan.\n"
            "Quyidagi tugma orqali davom eting:",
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
            f"👨‍👩‍👧 Biriktirilgan ota-onalar: <b>{stats['parents_linked']}</b>\n"
            f"💳 Joriy oyda to'lamaganlar: <b>{stats['unpaid_this_month']}</b>\n\n"
            f"Quyidagi menyudan kerakli bo'limni tanlang:\n"
            f"<i>Yaratuvchi: {esc(settings.creator_name)} ({esc(settings.creator_username)})</i>",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        return

    # 3) Foydalanuvchiga bog'langan yoki u ro'yxatdan o'tkazgan 1+ farzand bo'lsa
    children = await db.get_children_of_parent(user.id)
    if children:
        status_icons = {"approved": "✅", "pending": "⏳", "rejected": "❌"}
        lines = [
            f"{status_icons.get(c['status'], '•')} <b>{esc(c['full_name'])}</b> ({esc(c['grade'])})"
            for c in children
        ]
        await message.answer(
            f"👋 Assalomu alaykum! <b>{esc(settings.center_name)}</b> ga xush kelibsiz!\n\n"
            f"👨‍👩‍👧 <b>Sizning farzandlaringiz ({len(children)} ta):</b>\n"
            + "\n".join(lines)
            + "\n\nStatistika va kunlik hisobotlarni ko'rish uchun <b>👨‍👩‍👧 Farzandlarim</b> tugmasini bosing. "
            "Yana farzand qo'shish uchun <b>➕ Yana farzand qo'shish</b> ni tanlang.",
            parse_mode="HTML",
            reply_markup=parent_menu_keyboard(),
        )
        return

    # 4) Yangi foydalanuvchi
    await message.answer(
        f"👋 Assalomu alaykum! <b>{esc(settings.center_name)}</b> ga xush kelibsiz!\n\n"
        f"Davom etish uchun quyidagilardan birini tanlang:\n\n"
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
        f"• Har bir farzand bo'yicha kunlik davomat, uyga vazifa va statistika\n"
        f"• Oylik to'lov eslatmalari va markaz xabarnomalari\n\n"
        f"👨‍💻 <b>Bot yaratuvchisi:</b> {esc(settings.creator_name)} ({esc(settings.creator_username)})",
        parse_mode="HTML",
    )


@router.message(Command("cancel"))
@router.message(F.text.in_({"❌ Bekor qilish", "bekor qilish"}))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    if await db.is_logged_in_admin(message.from_user.id):
        kb = admin_main_keyboard()
    elif await db.get_children_of_parent(message.from_user.id):
        kb = parent_menu_keyboard()
    else:
        kb = ReplyKeyboardRemove()
    await message.answer("❌ Amal bekor qilindi.", reply_markup=kb)
