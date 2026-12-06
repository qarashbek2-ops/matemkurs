import asyncio
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.bot import bot
from app.config import settings
from app.database import db
from app.handlers.common import admin_main_keyboard
from app.handlers.student import cancel_keyboard
from app.scheduler import send_monthly_payment_reminders
from app.utils import (
    current_month_key,
    esc,
    format_month_uz,
    format_sum,
    safe_copy_message,
)

router = Router()

PAY_PAGE_SIZE = 8


class PaymentReminderNote(StatesGroup):
    waiting_note = State()


class BroadcastState(StatesGroup):
    waiting_message = State()
    confirm = State()


# ==================== OYLIK TO'LOVLAR ====================
async def _render_payments_view(page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    month_key = current_month_key()
    items = await db.get_payments_for_month(month_key)
    auto_enabled = (await db.get_setting("auto_payment_reminder", "true")) == "true"

    total = len(items)
    paid_count = sum(1 for i in items if i["status"] == "paid")
    unpaid_count = total - paid_count

    total_pages = max(1, (total + PAY_PAGE_SIZE - 1) // PAY_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = items[page * PAY_PAGE_SIZE : (page + 1) * PAY_PAGE_SIZE]

    rows = []
    for r in chunk:
        icon = "🟢" if r["status"] == "paid" else "🔴"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{icon} {r['full_name']} — {format_sum(r['amount'])}",
                    callback_data=f"pay_toggle:{r['student_id']}:{page}",
                )
            ]
        )

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"pay_page:{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"pay_page:{page + 1}"))
    if nav:
        rows.append(nav)

    rows.append(
        [
            InlineKeyboardButton(
                text=f"📣 To'lamaganlarga eslatma yuborish ({unpaid_count})",
                callback_data="pay_remind_ask",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=f"⚙️ Avto-eslatma (oyning {settings.auto_payment_reminder_day}-kuni): "
                + ("✅ Yoqilgan" if auto_enabled else "⏸ O'chirilgan"),
                callback_data=f"pay_auto_toggle:{page}",
            )
        ]
    )

    text = (
        f"💳 <b>Oylik to'lovlar — {format_month_uz(month_key)}</b>\n"
        f"🟢 To'lagan: <b>{paid_count}</b> | 🔴 To'lamagan: <b>{unpaid_count}</b>\n\n"
        "<i>To'lov holatini o'zgartirish uchun o'quvchini bosing:</i>"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text == "💳 Oylik to'lovlar")
async def show_payments_menu(message: Message, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(message.from_user.id):
        return
    await state.clear()
    text, kb = await _render_payments_view(0)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("pay_page:"))
async def cb_pay_page(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    page = int(callback.data.split(":", 1)[1])
    text, kb = await _render_payments_view(page)
    await callback.answer()
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("pay_toggle:"))
async def cb_pay_toggle(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    _, sid_str, page_str = callback.data.split(":")
    await db.toggle_payment_status(int(sid_str), current_month_key())
    await callback.answer("✅ To'lov holati o'zgartirildi")
    text, kb = await _render_payments_view(int(page_str))
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("pay_auto_toggle:"))
async def cb_pay_auto_toggle(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    page = int(callback.data.split(":", 1)[1])
    cur = (await db.get_setting("auto_payment_reminder", "true")) == "true"
    await db.set_setting("auto_payment_reminder", "false" if cur else "true")
    await callback.answer("Sozlama saqlandi!")
    text, kb = await _render_payments_view(page)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "pay_remind_ask")
async def cb_pay_remind_ask(callback: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    await callback.answer()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚀 Darhol standart eslatmani yuborish",
                    callback_data="pay_remind_now",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✍️ Qo'shimcha izoh (karta raqami) bilan yuborish",
                    callback_data="pay_remind_note",
                )
            ],
        ]
    )
    await callback.message.answer(
        "📣 <b>To'lov qilmagan barcha o'quvchilarning ota-onalariga ogohlantirish yuborish</b>\n\n"
        "Qanday yuborilsin?",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data == "pay_remind_now")
async def cb_pay_remind_now(callback: CallbackQuery) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    await callback.answer("Yuborilmoqda...")
    res = await send_monthly_payment_reminders(force=True)
    await callback.message.edit_text(
        f"✅ <b>Oylik to'lov eslatmalari yuborildi ({format_month_uz(res['month_key'])})</b>\n\n"
        f"📨 Yuborildi: <b>{res['sent']}</b> ta\n"
        f"⏳ Ota-ona ulanmagan: <b>{res['unlinked']}</b> ta\n"
        f"⚠️ Xatolik: <b>{res['failed']}</b> ta",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "pay_remind_note")
async def cb_pay_remind_note(callback: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    await callback.answer()
    await state.set_state(PaymentReminderNote.waiting_note)
    await callback.message.answer(
        "✍️ Qo'shimcha izohni yozing (masalan: <i>To'lov uchun karta: 8600 **** **** ****</i>):",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(PaymentReminderNote.waiting_note)
async def process_payment_reminder_note(message: Message, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(message.from_user.id):
        return
    note = (message.text or "").strip()
    await state.clear()
    res = await send_monthly_payment_reminders(custom_note=note, force=True)
    await message.answer(
        f"✅ <b>Oylik to'lov eslatmalari yuborildi ({format_month_uz(res['month_key'])})</b>\n\n"
        f"📨 Yuborildi: <b>{res['sent']}</b> ta\n"
        f"⏳ Ota-ona ulanmagan: <b>{res['unlinked']}</b> ta\n"
        f"⚠️ Xatolik: <b>{res['failed']}</b> ta",
        parse_mode="HTML",
        reply_markup=admin_main_keyboard(),
    )


# ==================== REKLAMA / XABARNOMA / ESLATMA YUBORISH ====================
@router.message(F.text == "📢 Xabarnoma / Reklama")
async def show_broadcast_menu(message: Message, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(message.from_user.id):
        return
    await state.clear()
    groups = await db.get_distinct_groups()
    rows = [
        [InlineKeyboardButton(text="👨‍👩‍👧 Barcha ota-onalarga", callback_data="bc_target:parents")],
        [InlineKeyboardButton(text="🎓 Barcha o'quvchilarga", callback_data="bc_target:students")],
        [InlineKeyboardButton(text="👥 Hammaga (o'quvchilar + ota-onalar)", callback_data="bc_target:all")],
    ]
    for grp in groups:
        rows.append(
            [InlineKeyboardButton(text=f"🎯 Guruh: {grp}", callback_data=f"bc_group:{grp}")]
        )
    await message.answer(
        "📢 <b>Xabarnoma, reklama yoki eslatma yuborish</b>\n\n"
        "Kimga yubormoqchisiz? Auditoriyani tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("bc_target:"))
async def cb_bc_target(callback: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    target = callback.data.split(":", 1)[1]
    labels = {
        "parents": "Barcha ota-onalar",
        "students": "Barcha o'quvchilar",
        "all": "Hamma (o'quvchilar + ota-onalar)",
    }
    await state.set_state(BroadcastState.waiting_message)
    await state.update_data(target=target, group_name=None, label=labels.get(target, target))
    await callback.answer()
    await callback.message.answer(
        f"🎯 Auditoriya: <b>{esc(labels.get(target, target))}</b>\n\n"
        "Endi yubormoqchi bo'lgan xabaringizni jo'nating.\n"
        "<i>Matn, rasm, video yoki fayl yuborishingiz mumkin:</i>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data.startswith("bc_group:"))
async def cb_bc_group(callback: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    grp = callback.data.split(":", 1)[1]
    await state.set_state(BroadcastState.waiting_message)
    await state.update_data(target="group", group_name=grp, label=f"Guruh: {grp}")
    await callback.answer()
    await callback.message.answer(
        f"🎯 Auditoriya: <b>Guruh — {esc(grp)}</b>\n\n"
        "Endi yubormoqchi bo'lgan xabaringizni (matn, rasm, video yoki fayl) jo'nating:",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(BroadcastState.waiting_message)
async def receive_broadcast_content(message: Message, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(message.from_user.id):
        return
    data = await state.get_data()
    recipients = await db.get_broadcast_recipients(data["target"], data["group_name"])
    if not recipients:
        await state.clear()
        await message.answer(
            "⚠️ Tanlangan auditoriyada botga ulangan foydalanuvchilar topilmadi.",
            reply_markup=admin_main_keyboard(),
        )
        return

    await state.update_data(
        from_chat_id=message.chat.id,
        message_id=message.message_id,
        recipient_count=len(recipients),
    )
    await state.set_state(BroadcastState.confirm)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✅ Ha, {len(recipients)} kishiga yuborish",
                    callback_data="bc_confirm:yes",
                )
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="bc_confirm:no")],
        ]
    )
    await message.answer(
        f"📨 <b>Xabarnomani tasdiqlang</b>\n\n"
        f"🎯 Auditoriya: <b>{esc(data['label'])}</b>\n"
        f"👥 Qabul qiluvchilar soni: <b>{len(recipients)}</b> kishi\n\n"
        "Yuqoridagi xabar barchaga yuborilsinmi?",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(BroadcastState.confirm, F.data == "bc_confirm:no")
async def cb_bc_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Bekor qilindi")
    await callback.message.edit_text("❌ Xabarnoma yuborish bekor qilindi.")
    await callback.message.answer("Admin menyusi:", reply_markup=admin_main_keyboard())


@router.callback_query(BroadcastState.confirm, F.data == "bc_confirm:yes")
async def cb_bc_send(callback: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_logged_in_admin(callback.from_user.id):
        return
    data = await state.get_data()
    await state.clear()
    await callback.answer("Yuborilmoqda...")
    await callback.message.edit_text("⏳ Xabarnoma yuborilmoqda, kuting...")

    recipients = await db.get_broadcast_recipients(data["target"], data["group_name"])
    sent = 0
    blocked = 0
    failed = 0

    for uid in recipients:
        ok, detail = await safe_copy_message(
            bot,
            chat_id=uid,
            from_chat_id=data["from_chat_id"],
            message_id=data["message_id"],
        )
        if ok:
            sent += 1
        elif detail == "blocked":
            blocked += 1
        else:
            failed += 1
        await asyncio.sleep(0.05)

    await callback.message.answer(
        f"✅ <b>Xabarnoma yuborish yakunlandi!</b>\n\n"
        f"📨 Yetkazildi: <b>{sent}</b> kishiga\n"
        f"🚫 Botni bloklagan: <b>{blocked}</b> kishi\n"
        f"⚠️ Boshqa xatolik: <b>{failed}</b>",
        parse_mode="HTML",
        reply_markup=admin_main_keyboard(),
    )
