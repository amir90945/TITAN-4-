from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import joinedload

from app.config import Config
from app.keyboards import admin_home_keyboard, back, inline
from app.models import DiscountCode, InventoryItem, Order, Product, Ticket, TicketMessage, User, WalletTopup
from app.services import (
    add_inventory_links,
    add_ticket_message,
    approve_card_order,
    approve_topup,
    create_discount,
    find_user,
    fulfill_pending_rewards,
    get_setting,
    product_stock,
    referral_purchase_reward,
    reject_card_order,
    reject_topup,
    set_setting,
    user_stats,
)
from app.states import AdminStates
from app.ui import ADMIN_TEXT, money, panel, user_label


class AdminOnly(BaseFilter):
    def __init__(self, admin_ids: frozenset[int]) -> None:
        self.admin_ids = admin_ids

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return bool(event.from_user and event.from_user.id in self.admin_ids)


async def send_admin_home(message: Message, sessions: async_sessionmaker) -> None:
    async with sessions() as session:
        users = int(await session.scalar(select(func.count(User.telegram_id))) or 0)
        pending_orders = int(await session.scalar(select(func.count(Order.id)).where(Order.status == "PENDING_REVIEW")) or 0)
        pending_topups = int(await session.scalar(select(func.count(WalletTopup.id)).where(WalletTopup.status == "PENDING_REVIEW")) or 0)
        stock = int(await session.scalar(select(func.count(InventoryItem.id)).where(InventoryItem.used.is_(False))) or 0)
    text = ADMIN_TEXT + f"\n\n👥 کاربران: <b>{users}</b> | 🧾 فیش خرید: <b>{pending_orders}</b> | 💳 فیش شارژ: <b>{pending_topups}</b> | 🔗 موجودی کل: <b>{stock}</b>"
    await message.answer(text, reply_markup=admin_home_keyboard())


async def _deliver_rewards(bot: Bot, deliveries) -> None:
    for reward in deliveries:
        text = reward.text + (f"\n\n<code>{escape(reward.payload)}</code>" if reward.payload else "")
        try:
            await bot.send_message(reward.user_id, text)
        except Exception:
            pass


def build_admin_router(config: Config, sessions: async_sessionmaker) -> Router:
    router = Router(name="admin")
    admin_filter = AdminOnly(config.admin_ids)
    router.message.filter(admin_filter)
    router.callback_query.filter(admin_filter)

    @router.message(Command("admin"))
    async def admin_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        await send_admin_home(message, sessions)

    @router.callback_query(F.data == "adm:home")
    async def admin_home(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await send_admin_home(callback.message, sessions)

    async def send_products(message: Message, stock_mode: bool = False) -> None:
        async with sessions() as session:
            products = (await session.scalars(select(Product).order_by(Product.volume_gb, Product.id))).all()
            rows_data = [(p, await product_stock(session, p.id)) for p in products]
        rows = []
        for product, stock in rows_data:
            label = f"{'✅' if product.active else '⛔️'} {product.title} | {money(product.price_toman)} | {stock} لینک"
            callback_data = f"adm:inv:{product.id}" if stock_mode else f"adm:product:{product.id}"
            rows.append([(label, callback_data)])
        if not stock_mode:
            rows.append([("➕ افزودن بسته جدید", "adm:product:add")])
        rows.append([("⬅️ داشبورد", "adm:home")])
        await message.answer(panel("🔗 انبار لینک‌ها" if stock_mode else "📦 بسته‌ها و قیمت‌ها", "بسته موردنظر را انتخاب کنید."), reply_markup=inline(rows))

    @router.callback_query(F.data == "adm:products")
    async def products_menu(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await send_products(callback.message, False)

    @router.callback_query(F.data == "adm:stock")
    async def stock_menu(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await send_products(callback.message, True)

    @router.callback_query(F.data.startswith("adm:product:"), ~F.data.endswith(":add"))
    async def product_detail(callback: CallbackQuery) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            product = await session.get(Product, product_id)
            stock = await product_stock(session, product_id)
        if not product:
            await callback.answer("بسته پیدا نشد", show_alert=True)
            return
        await callback.answer()
        body = f"حجم: {product.volume_gb} گیگ\nقیمت: <b>{money(product.price_toman)}</b>\nوضعیت: {'فعال' if product.active else 'غیرفعال'}\nموجودی: <b>{stock}</b>"
        await callback.message.answer(
            panel(product.title, body),
            reply_markup=inline(
                [
                    [("💰 تغییر قیمت", f"adm:price:{product.id}"), ("🔁 فعال/غیرفعال", f"adm:toggle:{product.id}")],
                    [("➕ افزودن لینک", f"adm:inv:{product.id}")],
                    [("⬅️ بسته‌ها", "adm:products")],
                ]
            ),
        )

    @router.callback_query(F.data.startswith("adm:price:"))
    async def product_price_start(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        await state.set_state(AdminStates.product_price)
        await state.update_data(product_id=product_id)
        await callback.answer()
        await callback.message.answer("قیمت جدید را به تومان و فقط عدد وارد کنید:", reply_markup=inline([[("⬅️ لغو", f"adm:product:{product_id}")]]))

    @router.message(AdminStates.product_price, F.text)
    async def product_price_finish(message: Message, state: FSMContext) -> None:
        raw = message.text.replace(",", "").replace("٬", "").strip()
        if not raw.isdigit():
            await message.answer("قیمت باید فقط عدد باشد.", reply_markup=back("admin"))
            return
        data = await state.get_data()
        product_id = int(data["product_id"])
        async with sessions() as session:
            async with session.begin():
                product = await session.get(Product, product_id)
                if product:
                    product.price_toman = int(raw)
        await state.clear()
        await message.answer("✅ قیمت بروزرسانی شد.", reply_markup=inline([[("بازگشت به بسته", f"adm:product:{product_id}"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data.startswith("adm:toggle:"))
    async def product_toggle(callback: CallbackQuery) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            async with session.begin():
                product = await session.get(Product, product_id)
                if product:
                    product.active = not product.active
                    status = "فعال" if product.active else "غیرفعال"
                else:
                    status = "پیدا نشد"
        await callback.answer(f"وضعیت: {status}", show_alert=True)

    @router.callback_query(F.data == "adm:product:add")
    async def product_add_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(AdminStates.product_add_volume)
        await callback.answer()
        await callback.message.answer("حجم بسته جدید را به گیگ و فقط عدد وارد کنید:", reply_markup=inline([[("⬅️ لغو", "adm:products")]]))

    @router.message(AdminStates.product_add_volume, F.text)
    async def product_add_volume(message: Message, state: FSMContext) -> None:
        raw = message.text.strip()
        if not raw.isdigit() or int(raw) <= 0:
            await message.answer("حجم باید عدد مثبت باشد.")
            return
        await state.update_data(volume_gb=int(raw))
        await state.set_state(AdminStates.product_add_title)
        await message.answer("عنوان بسته را وارد کنید؛ مثال: بسته ویژه ۷۵ گیگ", reply_markup=inline([[("⬅️ لغو", "adm:products")]]))

    @router.message(AdminStates.product_add_title, F.text)
    async def product_add_title(message: Message, state: FSMContext) -> None:
        await state.update_data(title=message.text[:120])
        await state.set_state(AdminStates.product_add_price)
        await message.answer("قیمت بسته را به تومان وارد کنید:", reply_markup=inline([[("⬅️ لغو", "adm:products")]]))

    @router.message(AdminStates.product_add_price, F.text)
    async def product_add_price(message: Message, state: FSMContext) -> None:
        raw = message.text.replace(",", "").strip()
        if not raw.isdigit():
            await message.answer("قیمت باید فقط عدد باشد.")
            return
        data = await state.get_data()
        async with sessions() as session:
            async with session.begin():
                product = Product(title=data["title"], volume_gb=int(data["volume_gb"]), price_toman=int(raw), active=True)
                session.add(product)
                await session.flush()
                product_id = product.id
        await state.clear()
        await message.answer("✅ بسته جدید ساخته شد.", reply_markup=inline([[("مدیریت بسته", f"adm:product:{product_id}"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data.startswith("adm:inv:"))
    async def inventory_start(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            product = await session.get(Product, product_id)
            stock = await product_stock(session, product_id)
        if not product:
            await callback.answer("بسته پیدا نشد", show_alert=True)
            return
        await state.set_state(AdminStates.inventory_add)
        await state.update_data(product_id=product_id)
        await callback.answer()
        await callback.message.answer(
            panel("➕ افزودن لینک", f"بسته: {product.title}\nموجودی فعلی: {stock}\n\nهر لینک را در یک خط جداگانه ارسال کنید."),
            reply_markup=inline([[("⬅️ لغو", "adm:stock")]]),
        )

    @router.message(AdminStates.inventory_add, F.text)
    async def inventory_finish(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        product_id = int(data["product_id"])
        async with sessions() as session:
            async with session.begin():
                added, duplicate = await add_inventory_links(session, product_id, message.text)
                deliveries = await fulfill_pending_rewards(session) if added else []
        await state.clear()
        await _deliver_rewards(bot, deliveries)
        await message.answer(
            f"✅ {added} لینک اضافه شد.\n♻️ {duplicate} لینک تکراری نادیده گرفته شد.\n🎁 {len(deliveries)} جایزه معوق تحویل شد.",
            reply_markup=inline([[("افزودن لینک بیشتر", f"adm:inv:{product_id}"), ("داشبورد", "adm:home")]]),
        )

    @router.callback_query(F.data == "adm:orders")
    async def pending_orders(callback: CallbackQuery) -> None:
        async with sessions() as session:
            orders = (
                await session.scalars(
                    select(Order)
                    .options(joinedload(Order.product), joinedload(Order.user))
                    .where(Order.status == "PENDING_REVIEW")
                    .order_by(Order.id)
                    .limit(30)
                )
            ).all()
        rows = [[(f"#{o.id} | {o.product.title} | {money(o.final_price)}", f"adm:order:view:{o.id}")] for o in orders]
        rows.append([("⬅️ داشبورد", "adm:home")])
        await callback.answer()
        await callback.message.answer(panel("🧾 سفارش‌های در انتظار", f"تعداد: {len(orders)}"), reply_markup=inline(rows))

    @router.callback_query(F.data.startswith("adm:order:view:"))
    async def order_view(callback: CallbackQuery, bot: Bot) -> None:
        order_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            order = await session.scalar(select(Order).options(joinedload(Order.product), joinedload(Order.user)).where(Order.id == order_id))
        if not order:
            await callback.answer("سفارش پیدا نشد", show_alert=True)
            return
        caption = f"سفارش #{order.id}\nکاربر: {user_label(order.user_id, order.user.username, order.user.full_name)}\nبسته: {escape(order.product.title)}\nمبلغ: {money(order.final_price)}"
        await callback.answer()
        if order.receipt_file_id:
            await bot.send_photo(callback.from_user.id, order.receipt_file_id, caption=caption, reply_markup=inline([[('✅ تأیید', f'adm:order:ok:{order.id}'), ('❌ رد', f'adm:order:no:{order.id}')], [('⬅️ لیست', 'adm:orders')]]))
        else:
            await callback.message.answer(caption, reply_markup=inline([[('⬅️ لیست', 'adm:orders')]]))

    @router.callback_query(F.data.startswith("adm:order:ok:"))
    async def order_approve(callback: CallbackQuery, bot: Bot) -> None:
        order_id = int(callback.data.rsplit(":", 1)[1])
        result = await approve_card_order(sessions, order_id, callback.from_user.id)
        if result.ok:
            try:
                await bot.send_message(result.user_id, panel("✅ پرداخت تأیید شد", f"بسته: {escape(result.product_title or '')}\nلینک شما:\n<code>{escape(result.link or '')}</code>"))
            except Exception:
                pass
            async with sessions() as session:
                async with session.begin():
                    deliveries = await referral_purchase_reward(session, result.referrer_id)
            await _deliver_rewards(bot, deliveries)
        await callback.answer(result.message, show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

    @router.callback_query(F.data.startswith("adm:order:no:"))
    async def order_reject(callback: CallbackQuery, bot: Bot) -> None:
        order_id = int(callback.data.rsplit(":", 1)[1])
        result = await reject_card_order(sessions, order_id, callback.from_user.id)
        if result.ok:
            try:
                await bot.send_message(result.user_id, "❌ پرداخت شما تأیید نشد. برای پیگیری از بخش پشتیبانی تیکت ثبت کنید.")
            except Exception:
                pass
        await callback.answer(result.message, show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

    @router.callback_query(F.data == "adm:topups")
    async def pending_topups(callback: CallbackQuery) -> None:
        async with sessions() as session:
            topups = (
                await session.scalars(
                    select(WalletTopup).options(joinedload(WalletTopup.user)).where(WalletTopup.status == "PENDING_REVIEW").order_by(WalletTopup.id).limit(30)
                )
            ).all()
        rows = [[(f"#{t.id} | {money(t.amount_toman)} | {t.user.full_name}", f"adm:topup:view:{t.id}")] for t in topups]
        rows.append([("⬅️ داشبورد", "adm:home")])
        await callback.answer()
        await callback.message.answer(panel("💳 فیش‌های شارژ کیف پول", f"تعداد: {len(topups)}"), reply_markup=inline(rows))

    @router.callback_query(F.data.startswith("adm:topup:view:"))
    async def topup_view(callback: CallbackQuery, bot: Bot) -> None:
        topup_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            topup = await session.scalar(select(WalletTopup).options(joinedload(WalletTopup.user)).where(WalletTopup.id == topup_id))
        if not topup:
            await callback.answer("درخواست پیدا نشد", show_alert=True)
            return
        caption = f"شارژ #{topup.id}\nکاربر: {user_label(topup.user_id, topup.user.username, topup.user.full_name)}\nمبلغ: {money(topup.amount_toman)}"
        await callback.answer()
        await bot.send_photo(callback.from_user.id, topup.receipt_file_id, caption=caption, reply_markup=inline([[('✅ تأیید', f'adm:topup:ok:{topup.id}'), ('❌ رد', f'adm:topup:no:{topup.id}')], [('⬅️ لیست', 'adm:topups')]]))

    @router.callback_query(F.data.startswith("adm:topup:ok:"))
    async def topup_approve(callback: CallbackQuery, bot: Bot) -> None:
        topup_id = int(callback.data.rsplit(":", 1)[1])
        result = await approve_topup(sessions, topup_id, callback.from_user.id)
        if result.ok:
            try:
                await bot.send_message(result.user_id, f"✅ کیف پول شما {money(result.final_price or 0)} شارژ شد.\nموجودی جدید: {money(result.balance_after or 0)}")
            except Exception:
                pass
        await callback.answer(result.message, show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

    @router.callback_query(F.data.startswith("adm:topup:no:"))
    async def topup_reject(callback: CallbackQuery, bot: Bot) -> None:
        topup_id = int(callback.data.rsplit(":", 1)[1])
        result = await reject_topup(sessions, topup_id, callback.from_user.id)
        if result.ok:
            try:
                await bot.send_message(result.user_id, "❌ فیش شارژ کیف پول تأیید نشد.")
            except Exception:
                pass
        await callback.answer(result.message, show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

    @router.callback_query(F.data == "adm:users")
    async def users_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(AdminStates.user_search)
        await callback.answer()
        await callback.message.answer("آیدی عددی یا @username کاربر را ارسال کنید:", reply_markup=inline([[("⬅️ داشبورد", "adm:home")]]))

    @router.message(AdminStates.user_search, F.text)
    async def users_find(message: Message, state: FSMContext) -> None:
        async with sessions() as session:
            user = await find_user(session, message.text)
            stats = await user_stats(session, user.telegram_id) if user else None
        if not user:
            await message.answer("کاربر پیدا نشد. کاربر باید حداقل یک بار ربات را Start کرده باشد.", reply_markup=inline([[("جست‌وجوی دوباره", "adm:users"), ("داشبورد", "adm:home")]]))
            return
        await state.clear()
        body = (
            f"{user_label(user.telegram_id, user.username, user.full_name)}\n\n"
            f"💳 کیف پول: {money(stats['balance'])}\n"
            f"🛍 خریدها: {stats['orders']}\n"
            f"📦 حجم: {stats['volume']} گیگ\n"
            f"💰 مبلغ خرید: {money(stats['spent'])}\n"
            f"👥 دعوت‌ها: {stats['invites']}"
        )
        await message.answer(
            panel("👤 پرونده کاربر", body),
            reply_markup=inline(
                [
                    [("✉️ پیام خصوصی", f"adm:dm:{user.telegram_id}"), ("🎟 کدهای کاربر", f"adm:usercodes:{user.telegram_id}")],
                    [("🎁 ساخت تخفیف", f"adm:discount:user:{user.telegram_id}")],
                    [("🔎 جست‌وجوی دیگر", "adm:users"), ("⬅️ داشبورد", "adm:home")],
                ]
            ),
        )

    @router.callback_query(F.data.startswith("adm:dm:"))
    async def direct_message_start(callback: CallbackQuery, state: FSMContext) -> None:
        user_id = int(callback.data.rsplit(":", 1)[1])
        await state.set_state(AdminStates.direct_message)
        await state.update_data(target_user_id=user_id)
        await callback.answer()
        await callback.message.answer("پیام، عکس یا فایل را ارسال کنید تا عیناً برای کاربر فرستاده شود:", reply_markup=inline([[("⬅️ لغو", "adm:users")]]))

    @router.message(AdminStates.direct_message)
    async def direct_message_finish(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        target = int(data["target_user_id"])
        try:
            await message.copy_to(target)
            result = "✅ پیام برای کاربر ارسال شد."
        except Exception as exc:
            result = f"❌ ارسال ناموفق بود: <code>{type(exc).__name__}</code>\nممکن است کاربر ربات را مسدود کرده باشد."
        await state.clear()
        await message.answer(result, reply_markup=inline([[("جست‌وجوی کاربر", "adm:users"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data.startswith("adm:usercodes:"))
    async def user_codes(callback: CallbackQuery) -> None:
        user_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            codes = (await session.scalars(select(DiscountCode).where(DiscountCode.owner_user_id == user_id).order_by(DiscountCode.id.desc()).limit(30))).all()
        lines = [f"• <code>{c.code}</code> | {c.percent}٪ | {c.status}" for c in codes] or ["کدی ثبت نشده است."]
        await callback.answer()
        await callback.message.answer(panel(f"🎟 کدهای کاربر {user_id}", "\n".join(lines)), reply_markup=inline([[("⬅️ کاربران", "adm:users")]]))

    @router.callback_query(F.data == "adm:discount")
    async def discount_menu(callback: CallbackQuery) -> None:
        await callback.answer()
        await callback.message.answer(
            panel("🎟 ساخت کد تخفیف", "درصد را انتخاب کنید. هر کد ۳۰ روز اعتبار و یک بار امکان استفاده دارد."),
            reply_markup=inline(
                [
                    [("۵٪", "adm:discount:p:5"), ("۱۰٪", "adm:discount:p:10"), ("۱۵٪", "adm:discount:p:15")],
                    [("۲۰٪", "adm:discount:p:20"), ("۲۵٪", "adm:discount:p:25")],
                    [("⬅️ داشبورد", "adm:home")],
                ]
            ),
        )

    @router.callback_query(F.data.startswith("adm:discount:user:"))
    async def discount_for_known_user(callback: CallbackQuery, state: FSMContext) -> None:
        user_id = int(callback.data.rsplit(":", 1)[1])
        await state.update_data(discount_target=user_id)
        await callback.answer()
        await callback.message.answer("درصد کد برای این کاربر:", reply_markup=inline([[('۵٪', f'adm:discount:make:5:{user_id}'), ('۱۰٪', f'adm:discount:make:10:{user_id}'), ('۱۵٪', f'adm:discount:make:15:{user_id}')], [('۲۰٪', f'adm:discount:make:20:{user_id}'), ('۲۵٪', f'adm:discount:make:25:{user_id}')], [('⬅️ کاربران', 'adm:users')]]))

    @router.callback_query(F.data.startswith("adm:discount:p:"))
    async def discount_assignment(callback: CallbackQuery, state: FSMContext) -> None:
        percent = int(callback.data.rsplit(":", 1)[1])
        await state.update_data(discount_percent=percent)
        await callback.answer()
        await callback.message.answer(
            f"کد {percent}٪ برای چه کسی ساخته شود؟",
            reply_markup=inline([[("👤 کاربر مشخص", "adm:discount:specific"), ("🎲 کاربر تصادفی", "adm:discount:random")], [("⬅️ بازگشت", "adm:discount")]]),
        )

    @router.callback_query(F.data == "adm:discount:specific")
    async def discount_specific(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(AdminStates.discount_user)
        await callback.answer()
        await callback.message.answer("آیدی عددی یا @username کاربر را ارسال کنید:", reply_markup=inline([[("⬅️ لغو", "adm:discount")]]))

    @router.message(AdminStates.discount_user, F.text)
    async def discount_specific_finish(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        percent = int(data["discount_percent"])
        async with sessions() as session:
            async with session.begin():
                user = await find_user(session, message.text)
                code = await create_discount(session, percent, user.telegram_id) if user else None
        await state.clear()
        if not user or not code:
            await message.answer("کاربر پیدا نشد.", reply_markup=inline([[("تلاش دوباره", "adm:discount"), ("داشبورد", "adm:home")]]))
            return
        try:
            await bot.send_message(user.telegram_id, f"🎁 یک کد تخفیف {percent}٪ برای شما صادر شد:\n<code>{code.code}</code>\nاعتبار: ۳۰ روز")
            delivery = "و برای کاربر ارسال شد"
        except Exception:
            delivery = "اما ارسال پیام به کاربر ممکن نشد"
        await message.answer(f"✅ کد <code>{code.code}</code> ساخته شد {delivery}.", reply_markup=inline([[("ساخت کد دیگر", "adm:discount"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data == "adm:discount:random")
    async def discount_random(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        percent = int(data["discount_percent"])
        async with sessions() as session:
            async with session.begin():
                user = await session.scalar(select(User).order_by(func.random()).limit(1))
                code = await create_discount(session, percent, user.telegram_id) if user else None
        if not user or not code:
            await callback.answer("هنوز کاربری وجود ندارد", show_alert=True)
            return
        try:
            await bot.send_message(user.telegram_id, f"🎁 شما به‌صورت تصادفی یک کد تخفیف {percent}٪ دریافت کردید:\n<code>{code.code}</code>")
            sent = "ارسال شد"
        except Exception:
            sent = "ساخته شد اما ارسال پیام ممکن نشد"
        await callback.answer()
        await callback.message.answer(f"✅ کد <code>{code.code}</code> برای {user_label(user.telegram_id, user.username, user.full_name)} {sent}.", reply_markup=inline([[("ساخت کد دیگر", "adm:discount"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data.startswith("adm:discount:make:"))
    async def discount_make_known(callback: CallbackQuery, bot: Bot) -> None:
        _, _, _, percent_raw, user_raw = callback.data.split(":")
        percent, user_id = int(percent_raw), int(user_raw)
        async with sessions() as session:
            async with session.begin():
                user = await session.get(User, user_id)
                code = await create_discount(session, percent, user_id) if user else None
        if not code:
            await callback.answer("کاربر پیدا نشد", show_alert=True)
            return
        try:
            await bot.send_message(user_id, f"🎁 کد تخفیف {percent}٪ شما:\n<code>{code.code}</code>\nاعتبار: ۳۰ روز")
        except Exception:
            pass
        await callback.answer("کد ساخته شد", show_alert=True)

    @router.callback_query(F.data == "adm:tickets")
    async def tickets_menu(callback: CallbackQuery) -> None:
        async with sessions() as session:
            tickets = (await session.scalars(select(Ticket).order_by((Ticket.status == "OPEN").desc(), Ticket.updated_at.desc()).limit(40))).all()
        rows = [[(f"{'🟢' if t.status == 'OPEN' else '⚫️'} #{t.id} | {t.subject[:26]}", f"adm:ticket:{t.id}")] for t in tickets]
        rows.append([("⬅️ داشبورد", "adm:home")])
        await callback.answer()
        await callback.message.answer(panel("🎫 تیکت‌ها", f"تعداد نمایش‌داده‌شده: {len(tickets)}"), reply_markup=inline(rows))

    @router.callback_query(F.data.startswith("adm:ticket:"), ~F.data.contains(":reply:"), ~F.data.contains(":close:"), ~F.data.contains(":open:"))
    async def ticket_view(callback: CallbackQuery) -> None:
        ticket_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            ticket = await session.get(Ticket, ticket_id)
            messages = (await session.scalars(select(TicketMessage).where(TicketMessage.ticket_id == ticket_id).order_by(TicketMessage.id).limit(40))).all()
            user = await session.get(User, ticket.user_id) if ticket else None
        if not ticket:
            await callback.answer("تیکت پیدا نشد", show_alert=True)
            return
        conversation = "\n\n".join(f"<b>{'ادمین' if m.is_admin else 'کاربر'}:</b> {escape(m.text)}" for m in messages) or "بدون پیام"
        rows = []
        if ticket.status == "OPEN":
            rows.append([("✍️ پاسخ", f"adm:ticket:reply:{ticket.id}"), ("🔒 بستن", f"adm:ticket:close:{ticket.id}")])
        else:
            rows.append([("🔓 بازگشایی", f"adm:ticket:open:{ticket.id}")])
        rows.append([("⬅️ لیست تیکت‌ها", "adm:tickets")])
        await callback.answer()
        await callback.message.answer(panel(f"🎫 تیکت #{ticket.id} | {ticket.subject}", f"کاربر: {user_label(ticket.user_id, user.username if user else None, user.full_name if user else '')}\n\n{conversation}"), reply_markup=inline(rows))

    @router.callback_query(F.data.startswith("adm:ticket:reply:"))
    async def ticket_reply_start(callback: CallbackQuery, state: FSMContext) -> None:
        ticket_id = int(callback.data.rsplit(":", 1)[1])
        await state.set_state(AdminStates.ticket_reply)
        await state.update_data(ticket_id=ticket_id)
        await callback.answer()
        await callback.message.answer("پاسخ تیکت را ارسال کنید:", reply_markup=inline([[("⬅️ لغو", f"adm:ticket:{ticket_id}")]]))

    @router.message(AdminStates.ticket_reply, F.text)
    async def ticket_reply_finish(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        ticket_id = int(data["ticket_id"])
        async with sessions() as session:
            async with session.begin():
                ticket = await add_ticket_message(session, ticket_id, message.from_user.id, True, message.text)
        await state.clear()
        if not ticket:
            await message.answer("تیکت بسته یا حذف شده است.", reply_markup=admin_home_keyboard())
            return
        try:
            await bot.send_message(ticket.user_id, f"💬 پاسخ جدید برای تیکت #{ticket.id}:\n\n{escape(message.text)}", reply_markup=inline([[('مشاهده تیکت', f'ticket:view:{ticket.id}')]]))
        except Exception:
            pass
        await message.answer("✅ پاسخ ارسال شد.", reply_markup=inline([[("بازگشت به تیکت", f"adm:ticket:{ticket_id}"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data.startswith("adm:ticket:close:"))
    async def ticket_close(callback: CallbackQuery, bot: Bot) -> None:
        ticket_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            async with session.begin():
                ticket = await session.get(Ticket, ticket_id)
                if ticket:
                    ticket.status = "CLOSED"
        if ticket:
            try:
                await bot.send_message(ticket.user_id, f"🔒 تیکت #{ticket.id} بسته شد.")
            except Exception:
                pass
        await callback.answer("تیکت بسته شد", show_alert=True)

    @router.callback_query(F.data.startswith("adm:ticket:open:"))
    async def ticket_open(callback: CallbackQuery) -> None:
        ticket_id = int(callback.data.rsplit(":", 1)[1])
        async with sessions() as session:
            async with session.begin():
                ticket = await session.get(Ticket, ticket_id)
                if ticket:
                    ticket.status = "OPEN"
        await callback.answer("تیکت باز شد", show_alert=True)

    @router.callback_query(F.data == "adm:settings")
    async def settings_menu(callback: CallbackQuery) -> None:
        async with sessions() as session:
            card = await get_setting(session, "card_number", "تنظیم نشده")
            holder = await get_setting(session, "card_holder", "تنظیم نشده")
        await callback.answer()
        await callback.message.answer(panel("⚙️ تنظیمات پرداخت", f"شماره کارت: <code>{escape(card)}</code>\nصاحب کارت: <b>{escape(holder)}</b>"), reply_markup=inline([[('💳 تغییر شماره کارت', 'adm:setting:card'), ('👤 تغییر صاحب کارت', 'adm:setting:holder')], [('⬅️ داشبورد', 'adm:home')]]))

    @router.callback_query(F.data == "adm:setting:card")
    async def setting_card_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(AdminStates.card_number)
        await callback.answer()
        await callback.message.answer("شماره کارت جدید را ارسال کنید:", reply_markup=inline([[("⬅️ لغو", "adm:settings")]]))

    @router.message(AdminStates.card_number, F.text)
    async def setting_card_finish(message: Message, state: FSMContext) -> None:
        async with sessions() as session:
            async with session.begin():
                await set_setting(session, "card_number", message.text.strip())
        await state.clear()
        await message.answer("✅ شماره کارت ذخیره شد.", reply_markup=inline([[("تنظیمات", "adm:settings"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data == "adm:setting:holder")
    async def setting_holder_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(AdminStates.card_holder)
        await callback.answer()
        await callback.message.answer("نام صاحب کارت را ارسال کنید:", reply_markup=inline([[("⬅️ لغو", "adm:settings")]]))

    @router.message(AdminStates.card_holder, F.text)
    async def setting_holder_finish(message: Message, state: FSMContext) -> None:
        async with sessions() as session:
            async with session.begin():
                await set_setting(session, "card_holder", message.text.strip())
        await state.clear()
        await message.answer("✅ نام صاحب کارت ذخیره شد.", reply_markup=inline([[("تنظیمات", "adm:settings"), ("داشبورد", "adm:home")]]))

    @router.callback_query(F.data == "adm:stats")
    async def stats(callback: CallbackQuery) -> None:
        async with sessions() as session:
            users = int(await session.scalar(select(func.count(User.telegram_id))) or 0)
            orders = int(await session.scalar(select(func.count(Order.id)).where(Order.status == "APPROVED")) or 0)
            revenue = int(await session.scalar(select(func.coalesce(func.sum(Order.final_price), 0)).where(Order.status == "APPROVED")) or 0)
            topups = int(await session.scalar(select(func.coalesce(func.sum(WalletTopup.amount_toman), 0)).where(WalletTopup.status == "APPROVED")) or 0)
            stock = int(await session.scalar(select(func.count(InventoryItem.id)).where(InventoryItem.used.is_(False))) or 0)
            open_tickets = int(await session.scalar(select(func.count(Ticket.id)).where(Ticket.status == "OPEN")) or 0)
        body = f"👥 کاربران: <b>{users}</b>\n🛍 خرید موفق: <b>{orders}</b>\n💰 فروش ثبت‌شده: <b>{money(revenue)}</b>\n💳 مجموع شارژ تأییدشده: <b>{money(topups)}</b>\n🔗 لینک موجود: <b>{stock}</b>\n🎫 تیکت باز: <b>{open_tickets}</b>"
        await callback.answer()
        await callback.message.answer(panel("📊 آمار فروشگاه", body), reply_markup=inline([[("⬅️ داشبورد", "adm:home")]]))

    return router
