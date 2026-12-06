import secrets
import time

from aiogram import F, Router
from aiogram.filters import Command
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
from app.config import settings
from app.database import db
from app.handlers.common import admin_main_keyboard, parent_menu_keyboard
from app.handlers.student import cancel_keyboard, grade_keyboard, math_level_keyboard
from app.utils import (
    MATH_LEVEL_LABELS,
    build_parent_invite_link,
    esc,
    format_sum,
    normalize_uz_phone,
    safe_send_message,
)

router = Router()

PAGE_SIZE = 8
MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 300

_failed_logins: dict[int, list[float]] = {}


class AdminLogin(StatesGroup):
    waiting_password = State()


class AdminAddStudent(StatesGroup):
    full_name = State()
    student_phone = State()
    parent_phone = State()
    grade = State()
    math_level = State()
    group_name = State()
    monthly_fee = State()


class AdminEditStudent(StatesGroup):
    waiting_value = State()


class AdminPersonalReminder(StatesGroup):
    waiting_text = State()


class AdminBindParentManual(StatesGroup):
    waiting_user_query = State()


async def _is_admin(user_id: int) -> bool:
    return await db.is_logged_in_admin(user_id)


async def _send_stats(message: Message) -> None:
    stats = await db.get_dashboard_stats()
    auto_txt = "✅ Yoqilgan" if stats["auto_payment_reminder"] else "⏸ O'chirilgan"
    await message.answer(
        f"📊 <b>{esc(settings.center_name)} — Admin Paneli</b>\n\n"
        f"👥 Tasdiqlangan o'quvchilar: <b>{stats['total_approved']}</b>\n"
        f"⏳ Yangi arizalar: <b>{stats['pending_count']}</b>\n"
        f"👨‍👩‍👧 Biriktirilgan ota-onalar: <b>{stats['parents_linked']}</b>\n"
        f"✅ Bugun darsga kelganlar: <b>{stats['present_today']}</b>\n"
        f"💳 Joriy oyda to'lamaganlar: <b>{stats['unpaid_this_month']}</b>\n"
        f"🔔 Avto-eslatma (har oyning {settings.auto_payment_reminder_day}-kuni): <b>{auto_txt}</b>",
        parse_mode="HTML",
        reply_markup=admin_main_keyboard(),
    )


# ==================== ADMIN LOGIN / LOGOUT ====================
@router.message(Command("admin"))
async def cmd_admin_entry(message: Message, state: FSMContext) -> None:
    await state.clear()
    user_id = message.from_user.id

    if await _is_admin(user_id):
        await _send_stats(message)
        return

    now = time.time()
    rec = _failed_logins.get(user_id)
    if rec and rec[1] > now:
        left = int(rec[1] - now)
        await message.answer(
            f"🔒 Parol ko'p marta xato kiritildi. Iltimos, {left} soniyadan keyin qayta urinib ko'ring."
        )
        return

    await state.set_state(AdminLogin.waiting_password)
    await message.answer(
        "🔐 <b>Admin panelga kirish</b>\n\nIltimos, admin parolini kiriting:",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdminLogin.waiting_password)
async def process_admin_password(message: Message, state: FSMContext) -> None:
    user = message.from_user
    entered = (message.text or "").strip()

    try:
        await message.delete()
    except Exception:
        pass

    if secrets.compare_digest(entered, settings.admin_password):
        _failed_logins.pop(user.id, None)
        await state.clear()
        await db.register_admin_user(user.id, user.username or "", user.full_name or "")
        await message.answer(
            f"✅ <b>Xush kelibsiz, {esc(user.full_name)}!</b>\n"
            "Admin panel muvaffaqiyatli ochildi.",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        await _send_stats(message)
        return

    rec = _failed_logins.get(user.id, [0, 0.0])
    rec[0] += 1
    if rec[0] >= MAX_LOGIN_ATTEMPTS:
        rec[1] = time.time() + LOCKOUT_SECONDS
        rec[0] = 0
        _failed_logins[user.id] = rec
        await state.clear()
        await message.answer(
            "🚫 Parol 5 marta noto'g'ri kiritildi. 5 daqiqaga bloklandingiz.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return

    _failed_logins[user.id] = rec
    left_tries = MAX_LOGIN_ATTEMPTS - int(rec[0])
    await message.answer(
        f"❌ Parol noto'g'ri! Qolgan urinishlar: <b>{left_tries}</b>.\n"
        "Qayta kiriting yoki <b>❌ Bekor qilish</b> tugmasini bosing:",
        parse_mode="HTML",
    )


@router.message(F.text == "🚪 Chiqish")
async def cmd_admin_logout(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    await state.clear()
    await db.remove_admin_user(message.from_user.id)
    await message.answer(
        "🔒 Admin paneldan chiqdingiz.\nQayta kirish uchun /admin buyrug'ini yuborib parolni kiriting.",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(F.text == "📊 Statistika")
async def cmd_admin_stats(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    await state.clear()
    await _send_stats(message)


# ==================== YANGI ARIZALAR ====================
@router.message(F.text == "⏳ Yangi arizalar")
async def show_pending_students(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    await state.clear()
    pending = await db.list_students(status="pending")
    if not pending:
        await message.answer(
            "✅ Hozircha tasdiqlash kutayotgan yangi o'quvchilar yo'q.",
            reply_markup=admin_main_keyboard(),
        )
        return

    for s in pending[:15]:
        level_label = MATH_LEVEL_LABELS.get(s["math_level"], s["math_level"])
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ Tasdiqlash", callback_data=f"adm_approve:{s['id']}"
                    ),
                    InlineKeyboardButton(
                        text="❌ Rad etish", callback_data=f"adm_reject:{s['id']}"
                    ),
                ]
            ]
        )
        await message.answer(
            f"🆕 <b>{esc(s['full_name'])}</b>\n"
            f"🏫 Sinf: {esc(s['grade'])}\n"
            f"📐 Daraja: {esc(level_label)}\n"
            f"📱 O'quvchi: <code>{esc(s['student_phone'])}</code>\n"
            f"👨‍👩‍👧 Ota-ona tel: <code>{esc(s['parent_phone'])}</code>",
            parse_mode="HTML",
            reply_markup=kb,
        )


@router.callback_query(F.data.startswith("adm_approve:"))
async def cb_approve_student(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("⛔ Avval /admin orqali parol bilan kiring!", show_alert=True)
        return

    student_id = int(callback.data.split(":", 1)[1])
    student = await db.approve_student(student_id)
    if not student:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return

    await callback.answer("✅ O'quvchi tasdiqlandi!")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👨‍👩‍👧 Ota-onani biriktirish",
                    callback_data=f"stu_bind_parent:{student['id']}:0",
                )
            ]
        ]
    )
    await callback.message.edit_text(
        f"✅ <b>Tasdiqlandi va bazaga saqlandi!</b>\n\n"
        f"👤 {esc(student['full_name'])} ({esc(student['grade'])})\n"
        f"👨‍👩‍👧 Ota-ona tel: <code>{esc(student['parent_phone'])}</code>\n\n"
        "Endi pastdagi tugma orqali ota-onasini biriktirishingiz mumkin:",
        parse_mode="HTML",
        reply_markup=kb,
    )

    if student["student_telegram_id"]:
        await safe_send_message(
            bot,
            student["student_telegram_id"],
            f"🎉 Tabriklaymiz, <b>{esc(student['full_name'])}</b>!\n"
            f"Sizning arizangiz o'qituvchi tomonidan <b>tasdiqlandi</b>. Darslarda omad tilaymiz!",
        )


@router.callback_query(F.data.startswith("adm_reject:"))
async def cb_reject_student(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("⛔ Avval /admin orqali parol bilan kiring!", show_alert=True)
        return

    student_id = int(callback.data.split(":", 1)[1])
    student = await db.reject_student(student_id)
    if not student:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return

    await callback.answer("❌ Ariza rad etildi")
    await callback.message.edit_text(
        f"❌ <b>Rad etildi:</b> {esc(student['full_name'])}", parse_mode="HTML"
    )
    if student["student_telegram_id"]:
        await safe_send_message(
            bot,
            student["student_telegram_id"],
            "⚠️ Kechirasiz, sizning ro'yxatdan o'tish arizangiz tasdiqlanmadi. "
            "Ma'lumotlarni to'g'rilab /start orqali qayta yuborishingiz mumkin.",
        )


# ==================== ADMIN TOMONIDAN OTA-ONANI BIRIKTIRISH ====================
@router.callback_query(F.data.startswith("pbind_choose:"))
async def cb_pbind_choose_student(callback: CallbackQuery) -> None:
    """Ota-ona so'rov yuborganda admin unga farzand tanlaydi."""
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    _, parent_tg_str, page_str = callback.data.split(":")
    parent_tg = int(parent_tg_str)
    page = int(page_str)

    students = await db.list_students(status="approved")
    if not students:
        await callback.answer("Hali tasdiqlangan o'quvchilar yo'q!", show_alert=True)
        return

    total_pages = max(1, (len(students) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = students[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

    rows = [
        [
            InlineKeyboardButton(
                text=f"🎓 {s['full_name']} ({s['grade']})",
                callback_data=f"pbind_do:{parent_tg}:{s['id']}",
            )
        ]
        for s in chunk
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"pbind_choose:{parent_tg}:{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"pbind_choose:{parent_tg}:{page + 1}"))
    if nav:
        rows.append(nav)

    await callback.answer()
    await callback.message.edit_text(
        f"👨‍👩‍👧 Ushbu ota-onani (ID: <code>{parent_tg}</code>) qaysi o'quvchiga biriktirasiz?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("pbind_do:"))
async def cb_pbind_execute(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    _, parent_tg_str, sid_str = callback.data.split(":")
    parent_tg = int(parent_tg_str)
    sid = int(sid_str)

    student = await db.set_student_parent(sid, parent_tg)
    if not student:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return

    await callback.answer("✅ Ota-ona biriktirildi!")
    await callback.message.edit_text(
        f"✅ <b>Muvaffaqiyatli biriktirildi!</b>\n\n"
        f"🎓 O'quvchi: <b>{esc(student['full_name'])}</b> ({esc(student['grade'])})\n"
        f"👨‍👩‍👧 Ota-ona Telegram ID: <code>{parent_tg}</code>",
        parse_mode="HTML",
    )
    await safe_send_message(
        bot,
        parent_tg,
        f"✅ <b>O'qituvchi sizni farzandingizga biriktirdi!</b>\n\n"
        f"Endi <b>{esc(student['full_name'])}</b> ({esc(student['grade'])}) ning "
        f"kunlik davomati, uyga vazifalari va oylik to'lov eslatmalari shu botga kelib turadi.",
        reply_markup=parent_menu_keyboard(),
    )


@router.callback_query(F.data.startswith("stu_bind_parent:"))
async def cb_student_bind_parent_menu(callback: CallbackQuery) -> None:
    """Admin o'quvchi kartasidan turib ota-onani biriktiradi."""
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    _, sid_str, page_str = callback.data.split(":")
    sid = int(sid_str)
    s = await db.get_student_by_id(sid)
    if not s:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return

    recent_users = await db.list_recent_bot_users(limit=10)
    rows = []
    for u in recent_users:
        label = u["full_name"] or "Nomsiz"
        if u["username"]:
            label += f" (@{u['username']})"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"👤 {label}",
                    callback_data=f"stu_bind_set:{sid}:{u['telegram_id']}:{page_str}",
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="⌨️ @username yoki Telegram ID yozish",
                callback_data=f"stu_bind_manual:{sid}",
            )
        ]
    )
    if s["parent_telegram_id"]:
        rows.append(
            [
                InlineKeyboardButton(
                    text="❌ Ota-onani uzish",
                    callback_data=f"stu_unbind_parent:{sid}:{page_str}",
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"stu_view:{sid}:{page_str}")]
    )

    invite_link = build_parent_invite_link(s["parent_link_token"])
    await callback.answer()
    await callback.message.edit_text(
        f"👨‍👩‍👧 <b>{esc(s['full_name'])}</b> uchun ota-onani tanlang:\n\n"
        f"<i>Pastda botga kirgan oxirgi foydalanuvchilar chiqadi. "
        f"Agar ota-ona hali botga kirmagan bo'lsa, unga shu havolani bering (1 klikda ulanadi):</i>\n"
        f"{invite_link}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("stu_bind_set:"))
async def cb_student_bind_set(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    _, sid_str, ptg_str, page_str = callback.data.split(":")
    sid = int(sid_str)
    ptg = int(ptg_str)
    student = await db.set_student_parent(sid, ptg)
    if not student:
        return

    await callback.answer("✅ Ota-ona biriktirildi!")
    await safe_send_message(
        bot,
        ptg,
        f"✅ <b>O'qituvchi sizni farzandingizga biriktirdi!</b>\n\n"
        f"Endi <b>{esc(student['full_name'])}</b> ({esc(student['grade'])}) ning "
        f"kunlik davomati, uyga vazifalari va oylik to'lov eslatmalari shu botga kelib turadi.",
        reply_markup=parent_menu_keyboard(),
    )
    res = await _student_detail_view(sid, int(page_str))
    if res:
        await callback.message.edit_text(res[0], parse_mode="HTML", reply_markup=res[1])


@router.callback_query(F.data.startswith("stu_unbind_parent:"))
async def cb_student_unbind_parent(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    _, sid_str, page_str = callback.data.split(":")
    sid = int(sid_str)
    await db.set_student_parent(sid, None)
    await callback.answer("❌ Ota-ona uzildi")
    res = await _student_detail_view(sid, int(page_str))
    if res:
        await callback.message.edit_text(res[0], parse_mode="HTML", reply_markup=res[1])


@router.callback_query(F.data.startswith("stu_bind_manual:"))
async def cb_student_bind_manual_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    sid = int(callback.data.split(":", 1)[1])
    await callback.answer()
    await state.set_state(AdminBindParentManual.waiting_user_query)
    await state.update_data(student_id=sid)
    await callback.message.answer(
        "⌨️ Ota-onaning <b>@username</b> ini yoki <b>Telegram ID</b> raqamini yozing:\n"
        "<i>(Eslatma: ota-ona botga kamida bir marta /start bosgan bo'lishi kerak)</i>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdminBindParentManual.waiting_user_query)
async def process_bind_manual(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    q = (message.text or "").strip()
    data = await state.get_data()
    sid = data["student_id"]

    user_row = await db.find_bot_user(q)
    if user_row:
        ptg = user_row["telegram_id"]
    elif q.isdigit():
        ptg = int(q)
    else:
        await message.answer(
            "❌ Bunday @username bot foydalanuvchilari orasida topilmadi.\n"
            "Ota-ona avval botga /start bossin, keyin @username yoki Telegram ID sini kiriting:"
        )
        return

    student = await db.set_student_parent(sid, ptg)
    await state.clear()
    if not student:
        await message.answer("O'quvchi topilmadi.", reply_markup=admin_main_keyboard())
        return

    await safe_send_message(
        bot,
        ptg,
        f"✅ <b>O'qituvchi sizni farzandingizga biriktirdi!</b>\n\n"
        f"Endi <b>{esc(student['full_name'])}</b> ({esc(student['grade'])}) ning "
        f"kunlik davomati, uyga vazifalari va oylik to'lov eslatmalari shu botga kelib turadi.",
        reply_markup=parent_menu_keyboard(),
    )
    await message.answer(
        f"✅ <b>{esc(student['full_name'])}</b> ga ota-ona (ID: <code>{ptg}</code>) muvaffaqiyatli biriktirildi!",
        parse_mode="HTML",
        reply_markup=admin_main_keyboard(),
    )


# ==================== O'QUVCHILAR RO'YXATI, TAHRIRLASH, O'CHIRISH ====================
async def _render_students_page(page: int) -> tuple[str, InlineKeyboardMarkup]:
    students = await db.list_students(status="approved")
    total = len(students)
    if not total:
        return (
            "👥 Hozircha tasdiqlangan o'quvchilar yo'q.\n"
            "Yangi arizalarni tasdiqlang yoki <b>➕ O'quvchi qo'shish</b> orqali qo'shing.",
            InlineKeyboardMarkup(inline_keyboard=[]),
        )

    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = students[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

    rows = []
    for s in chunk:
        p_icon = "🔗" if s["parent_telegram_id"] else "⏳"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{p_icon} {s['full_name']} ({s['grade']})",
                    callback_data=f"stu_view:{s['id']}:{page}",
                )
            ]
        )

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"stu_page:{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"stu_page:{page + 1}"))
    if nav:
        rows.append(nav)

    text = (
        f"👥 <b>Tasdiqlangan o'quvchilar ({total} ta)</b> — Sahifa {page + 1}/{total_pages}\n"
        "<i>🔗 = ota-ona biriktirilgan | ⏳ = hali biriktirilmagan\n"
        "Ota-ona biriktirish, tahrirlash yoki o'chirish uchun o'quvchini tanlang:</i>"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text == "👥 O'quvchilar")
async def show_students_list(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    await state.clear()
    text, kb = await _render_students_page(0)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("stu_page:"))
async def cb_students_page(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    page = int(callback.data.split(":", 1)[1])
    text, kb = await _render_students_page(page)
    await callback.answer()
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


async def _student_detail_view(student_id: int, page: int) -> tuple[str, InlineKeyboardMarkup] | None:
    s = await db.get_student_by_id(student_id)
    if not s:
        return None
    level_label = MATH_LEVEL_LABELS.get(s["math_level"], s["math_level"])
    parent_status = (
        f"✅ Biriktirilgan (ID: <code>{s['parent_telegram_id']}</code>)"
        if s["parent_telegram_id"]
        else "⏳ Hali biriktirilmagan"
    )
    text = (
        f"👤 <b>{esc(s['full_name'])}</b>\n\n"
        f"🏫 <b>Sinf:</b> {esc(s['grade'])}\n"
        f"📐 <b>Daraja:</b> {esc(level_label)}\n"
        f"🏷 <b>Guruh:</b> {esc(s['group_name'])}\n"
        f"💰 <b>Oylik to'lov:</b> {format_sum(s['monthly_fee'])}\n"
        f"📱 <b>O'quvchi tel:</b> <code>{esc(s['student_phone'])}</code>\n"
        f"👨‍👩‍👧 <b>Ota-ona tel:</b> <code>{esc(s['parent_phone'])}</code>\n"
        f"📡 <b>Ota-ona holati:</b> {parent_status}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👨‍👩‍👧 Ota-onani biriktirish / almashtirish",
                    callback_data=f"stu_bind_parent:{s['id']}:{page}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Tahrirlash", callback_data=f"stu_edit_menu:{s['id']}:{page}"
                ),
                InlineKeyboardButton(
                    text="🔔 Eslatma yuborish", callback_data=f"stu_remind:{s['id']}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🗑 O'chirish", callback_data=f"stu_del_ask:{s['id']}:{page}"
                ),
                InlineKeyboardButton(
                    text="⬅️ Ro'yxatga qaytish", callback_data=f"stu_page:{page}"
                ),
            ],
        ]
    )
    return text, kb


@router.callback_query(F.data.startswith("stu_view:"))
async def cb_student_view(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    _, sid_str, page_str = callback.data.split(":")
    res = await _student_detail_view(int(sid_str), int(page_str))
    if not res:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return
    await callback.answer()
    await callback.message.edit_text(res[0], parse_mode="HTML", reply_markup=res[1])


@router.callback_query(F.data.startswith("stu_edit_menu:"))
async def cb_student_edit_menu(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    _, sid_str, page_str = callback.data.split(":")
    sid = int(sid_str)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="👤 Ism-familiya", callback_data=f"stu_ef:{sid}:full_name"),
                InlineKeyboardButton(text="🏫 Sinf", callback_data=f"stu_ef:{sid}:grade"),
            ],
            [
                InlineKeyboardButton(text="📱 O'quvchi tel", callback_data=f"stu_ef:{sid}:student_phone"),
                InlineKeyboardButton(text="👨‍👩‍👧 Ota-ona tel", callback_data=f"stu_ef:{sid}:parent_phone"),
            ],
            [
                InlineKeyboardButton(text="🏷 Guruh", callback_data=f"stu_ef:{sid}:group_name"),
                InlineKeyboardButton(text="💰 Oylik to'lov", callback_data=f"stu_ef:{sid}:monthly_fee"),
            ],
            [
                InlineKeyboardButton(text="📐 Daraja", callback_data=f"stu_ef:{sid}:math_level"),
                InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"stu_view:{sid}:{page_str}"),
            ],
        ]
    )
    await callback.answer()
    await callback.message.edit_text(
        "✏️ <b>Qaysi ma'lumotni tahrirlamoqchisiz?</b>",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("stu_ef:"))
async def cb_student_edit_field(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _is_admin(callback.from_user.id):
        await callback.answer("Ruxsat yo'q", show_alert=True)
        return
    _, sid_str, field = callback.data.split(":")
    sid = int(sid_str)
    await callback.answer()

    if field == "grade":
        await callback.message.edit_text(
            "🏫 Yangi sinfni tanlang:", reply_markup=grade_keyboard(prefix=f"edgrade_{sid}")
        )
        return
    if field == "math_level":
        await callback.message.edit_text(
            "📐 Yangi darajani tanlang:", reply_markup=math_level_keyboard(prefix=f"edlevel_{sid}")
        )
        return

    prompts = {
        "full_name": "Yangi ism-familiyani kiriting:",
        "student_phone": "Yangi o'quvchi telefon raqamini kiriting (masalan: +998901234567):",
        "parent_phone": "Yangi ota-ona telefon raqamini kiriting (masalan: +998901234567):",
        "group_name": "Yangi guruh nomini kiriting (masalan: Noldan A1):",
        "monthly_fee": "Yangi oylik to'lov summasini raqamda kiriting (masalan: 450000):",
    }
    await state.set_state(AdminEditStudent.waiting_value)
    await state.update_data(student_id=sid, field=field)
    await callback.message.answer(
        f"✏️ {prompts.get(field, 'Yangi qiymatni kiriting:')}",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data.startswith("edgrade_"))
async def cb_edit_grade_done(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    prefix, val = callback.data.split(":", 1)
    sid = int(prefix.split("_", 1)[1])
    await db.update_student_field(sid, "grade", val)
    await callback.answer("✅ Sinf yangilandi!")
    res = await _student_detail_view(sid, 0)
    if res:
        await callback.message.edit_text(res[0], parse_mode="HTML", reply_markup=res[1])


@router.callback_query(F.data.startswith("edlevel_"))
async def cb_edit_level_done(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    prefix, val = callback.data.split(":", 1)
    sid = int(prefix.split("_", 1)[1])
    await db.update_student_field(sid, "math_level", val)
    await callback.answer("✅ Daraja yangilandi!")
    res = await _student_detail_view(sid, 0)
    if res:
        await callback.message.edit_text(res[0], parse_mode="HTML", reply_markup=res[1])


@router.message(AdminEditStudent.waiting_value)
async def process_edit_value(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    sid = data["student_id"]
    field = data["field"]
    raw = (message.text or "").strip()

    if field in ("student_phone", "parent_phone"):
        val = normalize_uz_phone(raw)
        if not val:
            await message.answer("⚠️ Telefon raqami noto'g'ri. Masalan: +998901234567")
            return
    elif field == "monthly_fee":
        digits = "".join(ch for ch in raw if ch.isdigit())
        if not digits:
            await message.answer("⚠️ Summani faqat raqamda kiriting (masalan: 450000).")
            return
        val = int(digits)
    else:
        if len(raw) < 2:
            await message.answer("⚠️ Qiymat juda qisqa, qayta kiriting.")
            return
        val = raw

    await db.update_student_field(sid, field, val)
    await state.clear()
    await message.answer("✅ Ma'lumot muvaffaqiyatli yangilandi!", reply_markup=admin_main_keyboard())
    res = await _student_detail_view(sid, 0)
    if res:
        await message.answer(res[0], parse_mode="HTML", reply_markup=res[1])


# --- Delete student ---
@router.callback_query(F.data.startswith("stu_del_ask:"))
async def cb_delete_ask(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    _, sid_str, page_str = callback.data.split(":")
    s = await db.get_student_by_id(int(sid_str))
    if not s:
        await callback.answer("Topilmadi", show_alert=True)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Ha, butunlay o'chirish",
                    callback_data=f"stu_del_yes:{s['id']}:{page_str}",
                ),
                InlineKeyboardButton(
                    text="❌ Bekor qilish",
                    callback_data=f"stu_view:{s['id']}:{page_str}",
                ),
            ]
        ]
    )
    await callback.answer()
    await callback.message.edit_text(
        f"⚠️ <b>{esc(s['full_name'])}</b> ni bazadan butunlay o'chirib tashlaysizmi?\n"
        "<i>Uning davomat va to'lov yozuvlari ham o'chiriladi.</i>",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("stu_del_yes:"))
async def cb_delete_confirm(callback: CallbackQuery) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    _, sid_str, page_str = callback.data.split(":")
    deleted = await db.delete_student(int(sid_str))
    await callback.answer("🗑 O'quvchi o'chirildi")
    text, kb = await _render_students_page(int(page_str))
    name = esc(deleted["full_name"]) if deleted else "O'quvchi"
    await callback.message.edit_text(
        f"🗑 <b>{name}</b> bazadan o'chirildi.\n\n{text}",
        parse_mode="HTML",
        reply_markup=kb,
    )


# --- Personal reminder ---
@router.callback_query(F.data.startswith("stu_remind:"))
async def cb_personal_reminder_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _is_admin(callback.from_user.id):
        return
    sid = int(callback.data.split(":", 1)[1])
    s = await db.get_student_by_id(sid)
    if not s:
        await callback.answer("O'quvchi topilmadi", show_alert=True)
        return
    await callback.answer()
    await state.set_state(AdminPersonalReminder.waiting_text)
    await state.update_data(student_id=sid)
    await callback.message.answer(
        f"🔔 <b>{esc(s['full_name'])}</b> (va uning ota-onasi) uchun eslatma matnini yozing:",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdminPersonalReminder.waiting_text)
async def process_personal_reminder(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    s = await db.get_student_by_id(data["student_id"])
    await state.clear()
    if not s:
        await message.answer("O'quvchi topilmadi.", reply_markup=admin_main_keyboard())
        return

    text = (
        f"🔔 <b>{esc(settings.center_name)} — Eslatma</b>\n\n"
        f"👤 <b>O'quvchi:</b> {esc(s['full_name'])}\n"
        f"💬 {esc(message.text or '')}"
    )
    sent_to = []
    if s["parent_telegram_id"]:
        ok, _ = await safe_send_message(bot, s["parent_telegram_id"], text)
        if ok:
            sent_to.append("ota-ona")
    if s["student_telegram_id"]:
        ok, _ = await safe_send_message(bot, s["student_telegram_id"], text)
        if ok:
            sent_to.append("o'quvchi")

    if sent_to:
        await message.answer(
            f"✅ Eslatma yuborildi ({', '.join(sent_to)}).",
            reply_markup=admin_main_keyboard(),
        )
    else:
        await message.answer(
            "⚠️ Yuborib bo'lmadi: na o'quvchi, na ota-ona hali biriktirilmagan.",
            reply_markup=admin_main_keyboard(),
        )


# ==================== ALOHIDA O'QUVCHI QO'SHISH (ADMIN) ====================
@router.message(F.text == "➕ O'quvchi qo'shish")
async def start_manual_add(message: Message, state: FSMContext) -> None:
    if not await _is_admin(message.from_user.id):
        return
    await state.set_state(AdminAddStudent.full_name)
    await message.answer(
        "➕ <b>Yangi o'quvchini qo'lda qo'shish</b>\n\n"
        "1/7. O'quvchining <b>ism-familiyasini</b> kiriting:",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdminAddStudent.full_name)
async def add_step_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 3:
        await message.answer("⚠️ To'liq ism-familiya kiriting.")
        return
    await state.update_data(full_name=name)
    await state.set_state(AdminAddStudent.student_phone)
    await message.answer("2/7. O'quvchining telefon raqamini kiriting (<code>+998901234567</code>):", parse_mode="HTML")


@router.message(AdminAddStudent.student_phone)
async def add_step_student_phone(message: Message, state: FSMContext) -> None:
    phone = normalize_uz_phone(message.text or "")
    if not phone:
        await message.answer("⚠️ Raqam noto'g'ri. Masalan: <code>+998901234567</code>", parse_mode="HTML")
        return
    await state.update_data(student_phone=phone)
    await state.set_state(AdminAddStudent.parent_phone)
    await message.answer("3/7. Ota-onasining telefon raqamini kiriting (<code>+998901234567</code>):", parse_mode="HTML")


@router.message(AdminAddStudent.parent_phone)
async def add_step_parent_phone(message: Message, state: FSMContext) -> None:
    phone = normalize_uz_phone(message.text or "")
    if not phone:
        await message.answer("⚠️ Ota-ona raqami noto'g'ri. Masalan: <code>+998901234567</code>", parse_mode="HTML")
        return
    await state.update_data(parent_phone=phone)
    await state.set_state(AdminAddStudent.grade)
    await message.answer("4/7. Sinfini tanlang:", reply_markup=grade_keyboard(prefix="addgrade"))


@router.callback_query(AdminAddStudent.grade, F.data.startswith("addgrade:"))
async def add_step_grade(callback: CallbackQuery, state: FSMContext) -> None:
    grade = callback.data.split(":", 1)[1]
    await state.update_data(grade=grade)
    await state.set_state(AdminAddStudent.math_level)
    await callback.answer()
    await callback.message.edit_text(
        f"✅ Sinf: <b>{esc(grade)}</b>\n5/7. Matematika darajasini tanlang:",
        parse_mode="HTML",
        reply_markup=math_level_keyboard(prefix="addlevel"),
    )


@router.callback_query(AdminAddStudent.math_level, F.data.startswith("addlevel:"))
async def add_step_level(callback: CallbackQuery, state: FSMContext) -> None:
    level = callback.data.split(":", 1)[1]
    await state.update_data(math_level=level)
    await state.set_state(AdminAddStudent.group_name)
    await callback.answer()
    await callback.message.answer(
        "6/7. Guruh nomini yozing (masalan: <code>Noldan A1</code> yoki <code>Umumiy</code>):",
        parse_mode="HTML",
    )


@router.message(AdminAddStudent.group_name)
async def add_step_group(message: Message, state: FSMContext) -> None:
    grp = (message.text or "").strip() or "Umumiy"
    await state.update_data(group_name=grp)
    await state.set_state(AdminAddStudent.monthly_fee)
    await message.answer(
        f"7/7. Oylik to'lov summasini raqamda yozing (standart: <code>{settings.default_monthly_fee}</code>):",
        parse_mode="HTML",
    )


@router.message(AdminAddStudent.monthly_fee)
async def add_step_fee(message: Message, state: FSMContext) -> None:
    digits = "".join(ch for ch in (message.text or "") if ch.isdigit())
    fee = int(digits) if digits else settings.default_monthly_fee
    data = await state.get_data()
    await state.clear()

    student = await db.add_student_manually(
        full_name=data["full_name"],
        student_phone=data["student_phone"],
        parent_phone=data["parent_phone"],
        grade=data["grade"],
        math_level=data["math_level"],
        group_name=data["group_name"],
        monthly_fee=fee,
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👨‍👩‍👧 Ota-onani hoziroq biriktirish",
                    callback_data=f"stu_bind_parent:{student['id']}:0",
                )
            ]
        ]
    )
    await message.answer(
        f"✅ <b>O'quvchi muvaffaqiyatli qo'shildi!</b>\n\n"
        f"👤 {esc(student['full_name'])} ({esc(student['grade'])}, {esc(student['group_name'])})\n"
        f"💰 Oylik to'lov: {format_sum(student['monthly_fee'])}",
        parse_mode="HTML",
        reply_markup=admin_main_keyboard(),
    )
    await message.answer("Ota-onasini biriktirish uchun bosing:", reply_markup=kb)
