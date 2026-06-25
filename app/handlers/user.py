from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import joinedload

from app.config import Config
from app.keyboards import MAIN_MENU, back, inline, payment_keyboard, products_keyboard, receipt_review_keyboard, share_referral_keyboard
from app.middleware import UserSyncMiddleware
from app.models import DiscountCode, Order, Product, Ticket, TicketMessage, User, WalletTransaction
from app.services import (
    add_ticket_message,
    cancel_card_order,
    cancel_topup,
    create_card_order,
    create_ticket,
    create_topup,
    get_setting,
    list_sellable_products,
    product_stock,
    purchase_with_wallet,
    referral_invite_reward,
    referral_purchase_reward,
    submit_order_receipt,
    submit_topup_receipt,
    upsert_user,
    user_stats,
    validate_discount,
    wallet_balance,
)
from app.states import BuyStates, TicketStates, WalletStates
from app.ui import HOME_TEXT, money, panel, user_label


async def _send_rewards(bot: Bot, sessions: async_sessionmaker, referrer_id: int | None) -> None:
    if not referrer_id:
        return
    async with sessions() as session:
        async with session.begin():
            deliveries = await referral_purchase_reward(session, referrer_id)
    for reward in deliveries:
        text = reward.text
        if reward.payload:
            text += f"\n\n<code>{escape(reward.payload)}</code>"
        try:
            await bot.send_message(reward.user_id, text)
        except Exception:
            pass


async def _notify_admins(bot: Bot, admin_ids: frozenset[int], text: str, keyboard=None) -> None:
    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=keyboard)
        except Exception:
            pass


async def show_home(message: Message, store_name: str) -> None:
    await message.answer(HOME_TEXT.replace("فروشگاه سرویس اینترنت", escape(store_name)), reply_markup=MAIN_MENU)


def build_user_router(config: Config, sessions: async_sessionmaker) -> Router:
    router = Router(name="user")
    router.message.outer_middleware(UserSyncMiddleware(sessions))
    router.callback_query.outer_middleware(UserSyncMiddleware(sessions))

    @router.message(CommandStart())
    async def start_handler(message: Message, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        referrer_id: int | None = None
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) == 2 and parts[1].startswith("ref_"):
            raw = parts[1].removeprefix("ref_")
            if raw.isdigit():
                referrer_id = int(raw)

        created = False
        async with sessions() as session:
            async with session.begin():
                _, created = await upsert_user(
                    session,
                    message.from_user.id,
                    message.from_user.username,
                    message.from_user.full_name,
                    referrer_id,
                )
                deliveries = await referral_invite_reward(session, referrer_id) if created and referrer_id else []
        for reward in deliveries:
            text = reward.text + (f"\n\nکد شما: <code>{reward.payload}</code>" if reward.payload else "")
            try:
                await bot.send_message(reward.user_id, text)
            except Exception:
                pass
        await show_home(message, config.store_name)

    @router.message(Command("cancel"))
    async def cancel_command(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        async with sessions() as session:
            async with session.begin():
                if data.get("order_id"):
                    await cancel_card_order(session, int(data["order_id"]), message.from_user.id)
                if data.get("topup_id"):
                    await cancel_topup(session, int(data["topup_id"]), message.from_user.id)
        await state.clear()
        await message.answer("عملیات جاری لغو شد.", reply_markup=MAIN_MENU)

    @router.callback_query(F.data.startswith("nav:"))
    async def navigation(callback: CallbackQuery, state: FSMContext) -> None:
        target = callback.data.split(":", 1)[1]
        data = await state.get_data()
        async with sessions() as session:
            async with session.begin():
                if data.get("order_id"):
                    await cancel_card_order(session, int(data["order_id"]), callback.from_user.id)
                if data.get("topup_id"):
                    await cancel_topup(session, int(data["topup_id"]), callback.from_user.id)
        await state.clear()
        await callback.answer()
        if target == "buy":
            await send_products(callback.message)
        elif target == "wallet":
            await send_wallet(callback.message, callback.from_user.id)
        elif target == "support":
            await send_support(callback.message, callback.from_user.id)
        elif target == "admin" and callback.from_user.id in config.admin_ids:
            from app.handlers.admin import send_admin_home

            await send_admin_home(callback.message, sessions)
        else:
            await show_home(callback.message, config.store_name)

    async def send_products(message: Message) -> None:
        async with sessions() as session:
            items = await list_sellable_products(session)
        rows = [(p.id, p.title, p.price_toman, stock) for p, stock in items]
        body = "بسته موردنظر را انتخاب کنید. بسته‌های بدون قیمت یا موجودی قابل خرید نیستند."
        await message.answer(panel("🛍 انتخاب بسته", body), reply_markup=products_keyboard(rows))

    @router.message(Command("buy"))
    @router.message(F.text == "🛍 خرید سرویس")
    async def buy_menu(message: Message, state: FSMContext) -> None:
        await state.clear()
        await send_products(message)

    @router.callback_query(F.data.startswith("buy:p:"))
    async def product_detail(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        product_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            product = await session.get(Product, product_id)
            stock = await product_stock(session, product_id)
        if not product:
            await callback.message.answer("بسته پیدا نشد.", reply_markup=back("buy"))
            return
        body = (
            f"📦 حجم: <b>{product.volume_gb} گیگ</b>\n"
            f"💰 قیمت: <b>{money(product.price_toman)}</b>\n"
            f"🔗 موجودی: <b>{stock}</b>"
        )
        if not product.active or product.price_toman <= 0 or stock <= 0:
            await callback.message.answer(panel(product.title, body, "این بسته فعلاً قابل خرید نیست."), reply_markup=back("buy"))
            return
        await state.update_data(product_id=product_id, discount_code=None)
        await callback.message.answer(
            panel(product.title, body, "کد تخفیف دارید؟"),
            reply_markup=inline(
                [
                    [("🎟 وارد کردن کد", f"buy:code:{product_id}"), ("ادامه بدون کد", f"buy:nocode:{product_id}")],
                    [("⬅️ بازگشت", "nav:buy")],
                ]
            ),
        )

    @router.callback_query(F.data.startswith("buy:nocode:"))
    async def no_discount(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        await state.update_data(product_id=product_id, discount_code=None)
        await callback.answer()
        await callback.message.answer("روش پرداخت را انتخاب کنید:", reply_markup=payment_keyboard(product_id, False))

    @router.callback_query(F.data.startswith("buy:code:"))
    async def ask_discount(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        await state.set_state(BuyStates.discount_code)
        await state.update_data(product_id=product_id)
        await callback.answer()
        await callback.message.answer(
            "کد تخفیف را ارسال کنید:",
            reply_markup=inline([[("ادامه بدون کد", f"buy:nocode:{product_id}")], [("⬅️ بازگشت", "nav:buy")]]),
        )

    @router.message(BuyStates.discount_code, F.text)
    async def receive_discount(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        product_id = int(data["product_id"])
        async with sessions() as session:
            code = await validate_discount(session, message.text, message.from_user.id)
        if code is None:
            await message.answer("این کد معتبر نیست، منقضی شده یا متعلق به کاربر دیگری است.", reply_markup=back("buy"))
            return
        await state.update_data(discount_code=code.code)
        await state.set_state(None)
        await message.answer(
            f"✅ کد <code>{code.code}</code> با تخفیف {code.percent}٪ پذیرفته شد.\n\nروش پرداخت را انتخاب کنید:",
            reply_markup=payment_keyboard(product_id, True),
        )

    @router.callback_query(F.data.startswith("buy:w:"))
    async def wallet_purchase(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        data = await state.get_data()
        code = data.get("discount_code")
        await callback.answer("در حال ثبت خرید…")
        result = await purchase_with_wallet(sessions, callback.from_user.id, product_id, code)
        if not result.ok:
            extra = ""
            if result.balance_after is not None and result.final_price is not None:
                extra = f"\n\nموجودی: {money(result.balance_after)}\nمبلغ لازم: {money(result.final_price)}"
            await callback.message.answer(f"❌ {result.message}{extra}", reply_markup=inline([[("➕ شارژ کیف پول", "nav:wallet")], [("⬅️ بسته‌ها", "nav:buy")]]))
            return
        await state.clear()
        await callback.message.answer(
            panel(
                "✅ خرید موفق",
                f"📦 {escape(result.product_title or '')}\n💰 مبلغ پرداختی: {money(result.final_price or 0)}\n💳 مانده کیف پول: {money(result.balance_after or 0)}\n\nلینک شما:\n<code>{escape(result.link or '')}</code>",
                "لینک را در محل امن نگهداری کنید.",
            ),
            reply_markup=back("home", "🏠 خانه"),
        )
        await _send_rewards(bot, sessions, result.referrer_id)

    @router.callback_query(F.data.startswith("buy:c:"))
    async def card_purchase(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        data = await state.get_data()
        code = data.get("discount_code")
        try:
            async with sessions() as session:
                async with session.begin():
                    order = await create_card_order(session, callback.from_user.id, product_id, code)
                    card_number = await get_setting(session, "card_number", "تنظیم نشده")
                    card_holder = await get_setting(session, "card_holder", "تنظیم نشده")
        except ValueError as exc:
            await callback.answer()
            await callback.message.answer(f"❌ {exc}", reply_markup=back("buy"))
            return
        await state.set_state(BuyStates.receipt)
        await state.update_data(order_id=order.id, product_id=product_id, discount_code=code)
        await callback.answer()
        await callback.message.answer(
            panel(
                "🧾 پرداخت کارت‌به‌کارت",
                f"مبلغ: <b>{money(order.final_price)}</b>\nشماره کارت: <code>{escape(card_number)}</code>\nبه نام: <b>{escape(card_holder)}</b>\n\nپس از پرداخت، تصویر فیش را همین‌جا ارسال کنید.",
                f"شماره سفارش: {order.id}",
            ),
            reply_markup=back("buy", "⬅️ لغو و بازگشت"),
        )

    @router.message(BuyStates.receipt, F.photo)
    async def order_receipt(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        order_id = int(data["order_id"])
        async with sessions() as session:
            async with session.begin():
                order = await submit_order_receipt(session, order_id, message.from_user.id, message.photo[-1].file_id)
        if order is None:
            await state.clear()
            await message.answer("این سفارش قابل ثبت نیست یا قبلاً ثبت شده است.", reply_markup=MAIN_MENU)
            return
        await state.clear()
        caption = (
            f"🧾 <b>فیش خرید جدید</b>\n\n"
            f"سفارش: <code>{order.id}</code>\n"
            f"کاربر: {user_label(order.user_id, order.user.username, order.user.full_name)}\n"
            f"بسته: {escape(order.product.title)}\n"
            f"مبلغ: {money(order.final_price)}"
        )
        for admin_id in config.admin_ids:
            try:
                await bot.send_photo(admin_id, order.receipt_file_id, caption=caption, reply_markup=receipt_review_keyboard("order", order.id))
            except Exception:
                pass
        await message.answer("✅ فیش ثبت شد و پس از بررسی ادمین نتیجه برای شما ارسال می‌شود.", reply_markup=MAIN_MENU)

    @router.message(BuyStates.receipt)
    async def receipt_not_photo(message: Message) -> None:
        await message.answer("لطفاً فیش را به‌صورت عکس ارسال کنید.", reply_markup=back("buy", "⬅️ لغو خرید"))

    async def send_wallet(message: Message, user_id: int) -> None:
        async with sessions() as session:
            balance = await wallet_balance(session, user_id)
            txs = (
                await session.scalars(
                    select(WalletTransaction).where(WalletTransaction.user_id == user_id).order_by(WalletTransaction.id.desc()).limit(5)
                )
            ).all()
        history = "\n".join(
            f"• {'+' if tx.amount_toman > 0 else ''}{tx.amount_toman:,} | {tx.kind}"
            for tx in txs
        ) or "هنوز تراکنشی ثبت نشده است."
        await message.answer(
            panel("💳 کیف پول", f"موجودی فعلی: <b>{money(balance)}</b>\n\nآخرین تراکنش‌ها:\n{history}"),
            reply_markup=inline([[("➕ شارژ کیف پول", "wallet:topup")], [("🛍 خرید سرویس", "nav:buy")], [("🏠 خانه", "nav:home")]]),
        )

    @router.message(Command("wallet"))
    @router.message(F.text == "💳 کیف پول")
    async def wallet_menu(message: Message, state: FSMContext) -> None:
        await state.clear()
        await send_wallet(message, message.from_user.id)

    @router.callback_query(F.data == "wallet:topup")
    async def topup_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(WalletStates.amount)
        await callback.answer()
        await callback.message.answer("مبلغ شارژ را به تومان و فقط عدد وارد کنید؛ مثال: <code>150000</code>", reply_markup=back("wallet"))

    @router.message(WalletStates.amount, F.text)
    async def topup_amount(message: Message, state: FSMContext) -> None:
        raw = message.text.replace(",", "").replace("٬", "").strip()
        if not raw.isdigit():
            await message.answer("مبلغ باید فقط عدد باشد.", reply_markup=back("wallet"))
            return
        amount = int(raw)
        async with sessions() as session:
            async with session.begin():
                minimum = int(await get_setting(session, "min_topup_toman", "10000"))
                if amount < minimum:
                    await message.answer(f"حداقل مبلغ شارژ {money(minimum)} است.", reply_markup=back("wallet"))
                    return
                topup = await create_topup(session, message.from_user.id, amount)
                card_number = await get_setting(session, "card_number", "تنظیم نشده")
                card_holder = await get_setting(session, "card_holder", "تنظیم نشده")
        await state.set_state(WalletStates.receipt)
        await state.update_data(topup_id=topup.id)
        await message.answer(
            panel(
                "➕ شارژ کیف پول",
                f"مبلغ: <b>{money(amount)}</b>\nشماره کارت: <code>{escape(card_number)}</code>\nبه نام: <b>{escape(card_holder)}</b>\n\nپس از پرداخت، تصویر فیش را ارسال کنید.",
                f"شناسه درخواست: {topup.id}",
            ),
            reply_markup=back("wallet", "⬅️ لغو و بازگشت"),
        )

    @router.message(WalletStates.receipt, F.photo)
    async def topup_receipt(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        topup_id = int(data["topup_id"])
        async with sessions() as session:
            async with session.begin():
                topup = await submit_topup_receipt(session, topup_id, message.from_user.id, message.photo[-1].file_id)
        if topup is None:
            await state.clear()
            await message.answer("این درخواست قابل ثبت نیست.", reply_markup=MAIN_MENU)
            return
        await state.clear()
        caption = (
            f"💳 <b>فیش شارژ کیف پول</b>\n\n"
            f"درخواست: <code>{topup.id}</code>\n"
            f"کاربر: {user_label(topup.user_id, topup.user.username, topup.user.full_name)}\n"
            f"مبلغ: {money(topup.amount_toman)}"
        )
        for admin_id in config.admin_ids:
            try:
                await bot.send_photo(admin_id, topup.receipt_file_id, caption=caption, reply_markup=receipt_review_keyboard("topup", topup.id))
            except Exception:
                pass
        await message.answer("✅ فیش شارژ ثبت شد. نتیجه بررسی برای شما ارسال می‌شود.", reply_markup=MAIN_MENU)

    @router.message(WalletStates.receipt)
    async def topup_receipt_invalid(message: Message) -> None:
        await message.answer("لطفاً فیش را به‌صورت عکس ارسال کنید.", reply_markup=back("wallet", "⬅️ لغو شارژ"))

    @router.message(Command("orders"))
    @router.message(F.text == "📦 سفارش‌های من")
    async def my_orders(message: Message, state: FSMContext) -> None:
        await state.clear()
        async with sessions() as session:
            orders = (
                await session.scalars(
                    select(Order)
                    .options(joinedload(Order.product))
                    .where(Order.user_id == message.from_user.id)
                    .order_by(Order.id.desc())
                    .limit(10)
                )
            ).all()
        if not orders:
            await message.answer("هنوز سفارشی ندارید.", reply_markup=back("home"))
            return
        labels = {
            "APPROVED": "✅ تحویل‌شده",
            "PENDING_REVIEW": "⏳ در انتظار بررسی",
            "AWAITING_RECEIPT": "🧾 در انتظار فیش",
            "REJECTED": "❌ ردشده",
            "CANCELLED": "🚫 لغوشده",
        }
        chunks = []
        for order in orders:
            text = f"<b>#{order.id} | {escape(order.product.title)}</b>\n{labels.get(order.status, order.status)} | {money(order.final_price)}"
            if order.delivered_link:
                text += f"\n<code>{escape(order.delivered_link)}</code>"
            chunks.append(text)
        await message.answer(panel("📦 سفارش‌های من", "\n\n".join(chunks)), reply_markup=back("home"))

    @router.message(Command("codes"))
    @router.message(F.text == "🎟 کدهای من")
    async def my_codes(message: Message, state: FSMContext) -> None:
        await state.clear()
        async with sessions() as session:
            codes = (
                await session.scalars(
                    select(DiscountCode)
                    .where(DiscountCode.owner_user_id == message.from_user.id)
                    .order_by(DiscountCode.id.desc())
                    .limit(20)
                )
            ).all()
        if not codes:
            await message.answer("کد تخفیفی برای شما ثبت نشده است.", reply_markup=back("home"))
            return
        status_map = {"AVAILABLE": "✅ قابل استفاده", "USED": "مصرف‌شده", "RESERVED": "رزرو سفارش"}
        lines = [f"• <code>{c.code}</code> | {c.percent}٪ | {status_map.get(c.status, c.status)}" for c in codes]
        await message.answer(panel("🎟 کدهای من", "\n".join(lines), "اعتبار هر کد ۳۰ روز از زمان صدور است."), reply_markup=back("home"))

    @router.message(Command("referral"))
    @router.message(F.text == "🎁 دعوت و جایزه")
    async def referral(message: Message, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        me = await bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{message.from_user.id}"
        async with sessions() as session:
            invites = int(await session.scalar(select(func.count(User.telegram_id)).where(User.referrer_id == message.from_user.id)) or 0)
            qualified = int(
                await session.scalar(
                    select(func.count(func.distinct(User.telegram_id)))
                    .join(Order, Order.user_id == User.telegram_id)
                    .where(User.referrer_id == message.from_user.id, Order.status == "APPROVED")
                )
                or 0
            )
        body = (
            f"👥 دعوت‌شده‌ها: <b>{invites}</b>\n"
            f"🛍 دعوت‌شده‌های دارای خرید: <b>{qualified}</b>\n\n"
            "• هر ۵ دعوت: کد تخفیف ۱۰٪\n"
            "• هر ۳ دعوت دارای خرید: لینک ۱۰ گیگ\n\n"
            f"لینک اختصاصی:\n<code>{escape(link)}</code>"
        )
        await message.answer(panel("🎁 باشگاه دعوت", body), reply_markup=share_referral_keyboard(link))

    async def send_support(message: Message, user_id: int) -> None:
        async with sessions() as session:
            tickets = (
                await session.scalars(select(Ticket).where(Ticket.user_id == user_id).order_by(Ticket.id.desc()).limit(10))
            ).all()
        rows = [[("➕ ثبت تیکت جدید", "ticket:new")]]
        for ticket in tickets:
            icon = "🟢" if ticket.status == "OPEN" else "⚫️"
            rows.append([(f"{icon} #{ticket.id} {ticket.subject[:24]}", f"ticket:view:{ticket.id}")])
        rows.append([("🏠 خانه", "nav:home")])
        await message.answer(panel("🛟 پشتیبانی", "تیکت جدید ثبت کنید یا گفت‌وگوهای قبلی را باز کنید."), reply_markup=inline(rows))

    @router.message(Command("support"))
    @router.message(F.text == "🛟 پشتیبانی")
    async def support_menu(message: Message, state: FSMContext) -> None:
        await state.clear()
        await send_support(message, message.from_user.id)

    @router.callback_query(F.data == "ticket:new")
    async def ticket_new(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(TicketStates.subject)
        await callback.answer()
        await callback.message.answer("موضوع تیکت را کوتاه بنویسید:", reply_markup=back("support"))

    @router.message(TicketStates.subject, F.text)
    async def ticket_subject(message: Message, state: FSMContext) -> None:
        await state.update_data(ticket_subject=message.text[:180])
        await state.set_state(TicketStates.first_message)
        await message.answer("شرح کامل مشکل یا درخواست را ارسال کنید:", reply_markup=back("support"))

    @router.message(TicketStates.first_message, F.text)
    async def ticket_first_message(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        async with sessions() as session:
            async with session.begin():
                ticket = await create_ticket(session, message.from_user.id, data["ticket_subject"], message.text)
        await state.clear()
        await _notify_admins(
            bot,
            config.admin_ids,
            f"🎫 <b>تیکت جدید #{ticket.id}</b>\nکاربر: {user_label(message.from_user.id, message.from_user.username, message.from_user.full_name)}\nموضوع: {escape(ticket.subject)}",
            inline([[('باز کردن تیکت', f'adm:ticket:{ticket.id}')]]),
        )
        await message.answer(f"✅ تیکت #{ticket.id} ثبت شد.", reply_markup=MAIN_MENU)

    @router.callback_query(F.data.startswith("ticket:view:"))
    async def ticket_view(callback: CallbackQuery) -> None:
        ticket_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            ticket = await session.get(Ticket, ticket_id)
            if not ticket or ticket.user_id != callback.from_user.id:
                await callback.answer("تیکت پیدا نشد", show_alert=True)
                return
            messages = (
                await session.scalars(select(TicketMessage).where(TicketMessage.ticket_id == ticket_id).order_by(TicketMessage.id).limit(30))
            ).all()
        conversation = "\n\n".join(
            f"<b>{'پشتیبانی' if item.is_admin else 'شما'}:</b> {escape(item.text)}" for item in messages
        )
        rows = []
        if ticket.status == "OPEN":
            rows.append([("✍️ ارسال پاسخ", f"ticket:reply:{ticket.id}")])
        rows.extend([[('⬅️ بازگشت', 'nav:support')]])
        await callback.answer()
        await callback.message.answer(panel(f"🎫 تیکت #{ticket.id} | {ticket.subject}", conversation or "بدون پیام"), reply_markup=inline(rows))

    @router.callback_query(F.data.startswith("ticket:reply:"))
    async def ticket_reply_start(callback: CallbackQuery, state: FSMContext) -> None:
        ticket_id = int(callback.data.rsplit(":", 1)[1])
        await state.set_state(TicketStates.reply)
        await state.update_data(ticket_id=ticket_id)
        await callback.answer()
        await callback.message.answer("پاسخ خود را ارسال کنید:", reply_markup=back("support"))

    @router.message(TicketStates.reply, F.text)
    async def ticket_reply(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        ticket_id = int(data["ticket_id"])
        async with sessions() as session:
            async with session.begin():
                existing_ticket = await session.get(Ticket, ticket_id)
                ticket = (
                    await add_ticket_message(session, ticket_id, message.from_user.id, False, message.text)
                    if existing_ticket and existing_ticket.user_id == message.from_user.id
                    else None
                )
        await state.clear()
        if ticket is None:
            await message.answer("تیکت بسته شده یا در دسترس نیست.", reply_markup=MAIN_MENU)
            return
        await _notify_admins(bot, config.admin_ids, f"💬 پاسخ جدید در تیکت #{ticket_id}", inline([[('باز کردن', f'adm:ticket:{ticket_id}')]]))
        await message.answer("✅ پاسخ ثبت شد.", reply_markup=MAIN_MENU)

    @router.message(F.text == "👤 حساب من")
    async def account(message: Message, state: FSMContext) -> None:
        await state.clear()
        async with sessions() as session:
            stats = await user_stats(session, message.from_user.id)
        body = (
            f"شناسه: <code>{message.from_user.id}</code>\n"
            f"نام کاربری: @{message.from_user.username if message.from_user.username else 'ندارد'}\n\n"
            f"💳 کیف پول: <b>{money(stats['balance'])}</b>\n"
            f"🛍 خرید موفق: <b>{stats['orders']}</b>\n"
            f"📦 حجم خریداری‌شده: <b>{stats['volume']} گیگ</b>\n"
            f"💰 مجموع خرید: <b>{money(stats['spent'])}</b>\n"
            f"👥 تعداد دعوت: <b>{stats['invites']}</b>"
        )
        await message.answer(panel("👤 حساب کاربری", body), reply_markup=back("home"))

    return router
