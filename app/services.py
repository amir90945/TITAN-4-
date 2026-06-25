from __future__ import annotations

import asyncio
import secrets
import string
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from app.models import (
    DiscountCode,
    InventoryItem,
    Order,
    Product,
    RewardGrant,
    Setting,
    Ticket,
    TicketMessage,
    User,
    Wallet,
    WalletTopup,
    WalletTransaction,
    utcnow,
)

_purchase_lock = asyncio.Lock()
_wallet_lock = asyncio.Lock()


@dataclass(slots=True)
class ActionResult:
    ok: bool
    message: str
    user_id: int | None = None
    link: str | None = None
    product_title: str | None = None
    final_price: int | None = None
    balance_after: int | None = None
    referrer_id: int | None = None


@dataclass(slots=True)
class RewardDelivery:
    user_id: int
    kind: str
    text: str
    payload: str | None = None


async def upsert_user(
    session: AsyncSession,
    user_id: int,
    username: str | None,
    full_name: str,
    referrer_id: int | None = None,
) -> tuple[User, bool]:
    user = await session.get(User, user_id)
    created = user is None
    if user is None:
        valid_referrer = referrer_id if referrer_id and referrer_id != user_id else None
        if valid_referrer and await session.get(User, valid_referrer) is None:
            valid_referrer = None
        user = User(
            telegram_id=user_id,
            username=username.lower() if username else None,
            full_name=full_name,
            referrer_id=valid_referrer,
        )
        session.add(user)
        session.add(Wallet(user_id=user_id, balance_toman=0))
        await session.flush()
    else:
        user.username = username.lower() if username else None
        user.full_name = full_name
        if await session.get(Wallet, user_id) is None:
            session.add(Wallet(user_id=user_id, balance_toman=0))
    return user, created


async def get_setting(session: AsyncSession, key: str, default: str = "") -> str:
    row = await session.get(Setting, key)
    return row.value if row else default


async def set_setting(session: AsyncSession, key: str, value: str) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value


async def wallet_balance(session: AsyncSession, user_id: int) -> int:
    wallet = await session.get(Wallet, user_id)
    return int(wallet.balance_toman if wallet else 0)


async def list_sellable_products(session: AsyncSession) -> list[tuple[Product, int]]:
    stock_subquery = (
        select(InventoryItem.product_id, func.count(InventoryItem.id).label("stock"))
        .where(InventoryItem.used.is_(False))
        .group_by(InventoryItem.product_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(Product, func.coalesce(stock_subquery.c.stock, 0))
            .outerjoin(stock_subquery, Product.id == stock_subquery.c.product_id)
            .where(Product.active.is_(True))
            .order_by(Product.volume_gb, Product.id)
        )
    ).all()
    return [(product, int(stock)) for product, stock in rows]


async def product_stock(session: AsyncSession, product_id: int) -> int:
    return int(
        await session.scalar(
            select(func.count(InventoryItem.id)).where(
                InventoryItem.product_id == product_id,
                InventoryItem.used.is_(False),
            )
        )
        or 0
    )


def generate_discount_code(percent: int) -> str:
    alphabet = string.ascii_uppercase + string.digits
    suffix = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"VPN{percent}-{suffix}"


async def create_discount(
    session: AsyncSession,
    percent: int,
    owner_user_id: int | None,
    *,
    source: str = "ADMIN",
    source_ref: str | None = None,
) -> DiscountCode:
    if percent not in {5, 10, 15, 20, 25}:
        raise ValueError("Discount percent must be 5, 10, 15, 20 or 25")
    if source_ref:
        existing = await session.scalar(select(DiscountCode).where(DiscountCode.source_ref == source_ref))
        if existing:
            return existing
    for _ in range(10):
        code_text = generate_discount_code(percent)
        exists = await session.scalar(select(DiscountCode.id).where(DiscountCode.code == code_text))
        if not exists:
            code = DiscountCode(
                code=code_text,
                percent=percent,
                owner_user_id=owner_user_id,
                expires_at=utcnow() + timedelta(days=30),
                source=source,
                source_ref=source_ref,
            )
            session.add(code)
            await session.flush()
            return code
    raise RuntimeError("Could not generate a unique discount code")


async def validate_discount(
    session: AsyncSession, code_text: str | None, user_id: int, *, lock: bool = False
) -> DiscountCode | None:
    if not code_text:
        return None
    query = select(DiscountCode).where(
        func.upper(DiscountCode.code) == code_text.strip().upper(),
        DiscountCode.status == "AVAILABLE",
        DiscountCode.expires_at > utcnow(),
        or_(DiscountCode.owner_user_id.is_(None), DiscountCode.owner_user_id == user_id),
    )
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


def final_price(product_price: int, discount: DiscountCode | None) -> tuple[int, int]:
    discount_amount = product_price * discount.percent // 100 if discount else 0
    return max(0, product_price - discount_amount), discount_amount


async def create_card_order(
    session: AsyncSession,
    user_id: int,
    product_id: int,
    discount_code_text: str | None,
) -> Order:
    old_orders = (
        await session.scalars(
            select(Order).where(Order.user_id == user_id, Order.status == "AWAITING_RECEIPT").with_for_update()
        )
    ).all()
    for old_order in old_orders:
        old_order.status = "CANCELLED"
        await release_order_discount(session, old_order)

    product = await session.get(Product, product_id)
    if product is None or not product.active or product.price_toman <= 0:
        raise ValueError("این بسته قابل خرید نیست")
    if await product_stock(session, product_id) <= 0:
        raise ValueError("موجودی این بسته تمام شده است")

    discount = await validate_discount(session, discount_code_text, user_id, lock=True)
    if discount_code_text and discount is None:
        raise ValueError("کد تخفیف معتبر نیست یا قبلاً استفاده شده است")
    price, discount_amount = final_price(product.price_toman, discount)
    order = Order(
        user_id=user_id,
        product_id=product.id,
        base_price=product.price_toman,
        discount_amount=discount_amount,
        final_price=price,
        discount_code_id=discount.id if discount else None,
        payment_method="CARD",
        status="AWAITING_RECEIPT",
    )
    session.add(order)
    await session.flush()
    if discount:
        discount.status = "RESERVED"
        discount.reserved_order_id = order.id
    return order


async def release_order_discount(session: AsyncSession, order: Order) -> None:
    if not order.discount_code_id:
        return
    code = await session.get(DiscountCode, order.discount_code_id)
    if code and code.status == "RESERVED" and code.reserved_order_id == order.id:
        code.status = "AVAILABLE"
        code.reserved_order_id = None


async def cancel_card_order(session: AsyncSession, order_id: int, user_id: int) -> bool:
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not order or order.user_id != user_id or order.status != "AWAITING_RECEIPT":
        return False
    order.status = "CANCELLED"
    await release_order_discount(session, order)
    return True


async def submit_order_receipt(
    session: AsyncSession, order_id: int, user_id: int, file_id: str
) -> Order | None:
    order = await session.scalar(
        select(Order).options(joinedload(Order.product), joinedload(Order.user)).where(Order.id == order_id).with_for_update()
    )
    if not order or order.user_id != user_id or order.status != "AWAITING_RECEIPT":
        return None
    order.receipt_file_id = file_id
    order.status = "PENDING_REVIEW"
    return order


async def _consume_inventory(
    session: AsyncSession,
    product_id: int,
    user_id: int,
    order_id: int | None,
    reason: str,
) -> InventoryItem | None:
    item = await session.scalar(
        select(InventoryItem)
        .where(InventoryItem.product_id == product_id, InventoryItem.used.is_(False))
        .order_by(InventoryItem.id)
        .with_for_update(skip_locked=True)
    )
    if item is None:
        return None
    item.used = True
    item.used_by = user_id
    item.order_id = order_id
    item.used_reason = reason
    item.used_at = utcnow()
    return item


async def approve_card_order(
    sessions: async_sessionmaker, order_id: int, admin_id: int
) -> ActionResult:
    async with _purchase_lock:
        async with sessions() as session:
            async with session.begin():
                order = await session.scalar(
                    select(Order)
                    .options(joinedload(Order.product), joinedload(Order.user))
                    .where(Order.id == order_id)
                    .with_for_update()
                )
                if not order:
                    return ActionResult(False, "سفارش پیدا نشد")
                if order.status != "PENDING_REVIEW":
                    return ActionResult(False, "این سفارش قبلاً بررسی شده است")
                item = await _consume_inventory(session, order.product_id, order.user_id, order.id, "PURCHASE")
                if item is None:
                    return ActionResult(False, "موجودی این بسته تمام شده است")
                order.status = "APPROVED"
                order.reviewed_at = utcnow()
                order.reviewed_by = admin_id
                order.delivered_link = item.access_link
                if order.discount_code_id:
                    code = await session.get(DiscountCode, order.discount_code_id)
                    if code:
                        code.status = "USED"
                        code.reserved_order_id = None
                        code.used_by = order.user_id
                        code.used_at = utcnow()
                return ActionResult(
                    True,
                    "سفارش تأیید شد",
                    user_id=order.user_id,
                    link=item.access_link,
                    product_title=order.product.title,
                    final_price=order.final_price,
                    referrer_id=order.user.referrer_id,
                )


async def reject_card_order(
    sessions: async_sessionmaker, order_id: int, admin_id: int
) -> ActionResult:
    async with sessions() as session:
        async with session.begin():
            order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
            if not order:
                return ActionResult(False, "سفارش پیدا نشد")
            if order.status != "PENDING_REVIEW":
                return ActionResult(False, "این سفارش قبلاً بررسی شده است")
            order.status = "REJECTED"
            order.reviewed_at = utcnow()
            order.reviewed_by = admin_id
            await release_order_discount(session, order)
            return ActionResult(True, "سفارش رد شد", user_id=order.user_id)


async def create_topup(session: AsyncSession, user_id: int, amount: int) -> WalletTopup:
    if amount <= 0:
        raise ValueError("مبلغ باید بیشتر از صفر باشد")
    topup = WalletTopup(user_id=user_id, amount_toman=amount, status="AWAITING_RECEIPT")
    session.add(topup)
    await session.flush()
    return topup


async def cancel_topup(session: AsyncSession, topup_id: int, user_id: int) -> bool:
    topup = await session.scalar(select(WalletTopup).where(WalletTopup.id == topup_id).with_for_update())
    if not topup or topup.user_id != user_id or topup.status != "AWAITING_RECEIPT":
        return False
    topup.status = "CANCELLED"
    return True


async def submit_topup_receipt(
    session: AsyncSession, topup_id: int, user_id: int, file_id: str
) -> WalletTopup | None:
    topup = await session.scalar(
        select(WalletTopup).options(joinedload(WalletTopup.user)).where(WalletTopup.id == topup_id).with_for_update()
    )
    if not topup or topup.user_id != user_id or topup.status != "AWAITING_RECEIPT":
        return None
    topup.receipt_file_id = file_id
    topup.status = "PENDING_REVIEW"
    return topup


async def approve_topup(
    sessions: async_sessionmaker, topup_id: int, admin_id: int
) -> ActionResult:
    async with _wallet_lock:
        async with sessions() as session:
            async with session.begin():
                topup = await session.scalar(select(WalletTopup).where(WalletTopup.id == topup_id).with_for_update())
                if not topup:
                    return ActionResult(False, "درخواست شارژ پیدا نشد")
                if topup.status != "PENDING_REVIEW":
                    return ActionResult(False, "این درخواست قبلاً بررسی شده است")
                wallet = await session.scalar(select(Wallet).where(Wallet.user_id == topup.user_id).with_for_update())
                if wallet is None:
                    wallet = Wallet(user_id=topup.user_id, balance_toman=0)
                    session.add(wallet)
                    await session.flush()
                wallet.balance_toman += topup.amount_toman
                topup.status = "APPROVED"
                topup.reviewed_at = utcnow()
                topup.reviewed_by = admin_id
                session.add(
                    WalletTransaction(
                        user_id=topup.user_id,
                        amount_toman=topup.amount_toman,
                        balance_after=wallet.balance_toman,
                        kind="TOPUP",
                        source_ref=f"TOPUP:{topup.id}",
                    )
                )
                return ActionResult(
                    True,
                    "کیف پول شارژ شد",
                    user_id=topup.user_id,
                    final_price=topup.amount_toman,
                    balance_after=wallet.balance_toman,
                )


async def reject_topup(
    sessions: async_sessionmaker, topup_id: int, admin_id: int
) -> ActionResult:
    async with sessions() as session:
        async with session.begin():
            topup = await session.scalar(select(WalletTopup).where(WalletTopup.id == topup_id).with_for_update())
            if not topup:
                return ActionResult(False, "درخواست شارژ پیدا نشد")
            if topup.status != "PENDING_REVIEW":
                return ActionResult(False, "این درخواست قبلاً بررسی شده است")
            topup.status = "REJECTED"
            topup.reviewed_at = utcnow()
            topup.reviewed_by = admin_id
            return ActionResult(True, "درخواست شارژ رد شد", user_id=topup.user_id, final_price=topup.amount_toman)


async def purchase_with_wallet(
    sessions: async_sessionmaker,
    user_id: int,
    product_id: int,
    discount_code_text: str | None,
) -> ActionResult:
    async with _wallet_lock, _purchase_lock:
        async with sessions() as session:
            async with session.begin():
                product = await session.scalar(select(Product).where(Product.id == product_id).with_for_update())
                if not product or not product.active or product.price_toman <= 0:
                    return ActionResult(False, "این بسته قابل خرید نیست")
                discount = await validate_discount(session, discount_code_text, user_id, lock=True)
                if discount_code_text and discount is None:
                    return ActionResult(False, "کد تخفیف معتبر نیست یا قبلاً استفاده شده است")
                price, discount_amount = final_price(product.price_toman, discount)
                wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user_id).with_for_update())
                if wallet is None or wallet.balance_toman < price:
                    balance = wallet.balance_toman if wallet else 0
                    return ActionResult(False, "موجودی کیف پول کافی نیست", balance_after=balance, final_price=price)

                item = await session.scalar(
                    select(InventoryItem)
                    .where(InventoryItem.product_id == product.id, InventoryItem.used.is_(False))
                    .order_by(InventoryItem.id)
                    .with_for_update(skip_locked=True)
                )
                if item is None:
                    return ActionResult(False, "موجودی این بسته تمام شده است")

                user = await session.get(User, user_id)
                order = Order(
                    user_id=user_id,
                    product_id=product.id,
                    base_price=product.price_toman,
                    discount_amount=discount_amount,
                    final_price=price,
                    discount_code_id=discount.id if discount else None,
                    payment_method="WALLET",
                    status="PROCESSING",
                )
                session.add(order)
                await session.flush()
                item.used = True
                item.used_by = user_id
                item.order_id = order.id
                item.used_reason = "PURCHASE"
                item.used_at = utcnow()

                wallet.balance_toman -= price
                order.status = "APPROVED"
                order.reviewed_at = utcnow()
                order.delivered_link = item.access_link
                session.add(
                    WalletTransaction(
                        user_id=user_id,
                        amount_toman=-price,
                        balance_after=wallet.balance_toman,
                        kind="PURCHASE",
                        source_ref=f"ORDER:{order.id}",
                    )
                )
                if discount:
                    discount.status = "USED"
                    discount.used_by = user_id
                    discount.used_at = utcnow()
                return ActionResult(
                    True,
                    "خرید با موفقیت انجام شد",
                    user_id=user_id,
                    link=item.access_link,
                    product_title=product.title,
                    final_price=price,
                    balance_after=wallet.balance_toman,
                    referrer_id=user.referrer_id if user else None,
                )


async def add_inventory_links(session: AsyncSession, product_id: int, raw_text: str) -> tuple[int, int]:
    links = [line.strip() for line in raw_text.splitlines() if line.strip()]
    added = 0
    duplicate = 0
    for link in dict.fromkeys(links):
        exists = await session.scalar(select(InventoryItem.id).where(InventoryItem.access_link == link))
        if exists:
            duplicate += 1
        else:
            session.add(InventoryItem(product_id=product_id, access_link=link))
            added += 1
    return added, duplicate


async def referral_invite_reward(session: AsyncSession, user_id: int) -> list[RewardDelivery]:
    invite_count = int(await session.scalar(select(func.count(User.telegram_id)).where(User.referrer_id == user_id)) or 0)
    deliveries: list[RewardDelivery] = []
    for milestone in range(1, invite_count // 5 + 1):
        ref = f"REF_INVITE_5:{user_id}:{milestone}"
        existing = await session.scalar(select(RewardGrant).where(RewardGrant.user_id == user_id, RewardGrant.kind == "INVITE_DISCOUNT", RewardGrant.milestone == milestone))
        if existing:
            continue
        code = await create_discount(session, 10, user_id, source="REFERRAL", source_ref=ref)
        session.add(RewardGrant(user_id=user_id, kind="INVITE_DISCOUNT", milestone=milestone, status="DELIVERED", payload=code.code, delivered_at=utcnow()))
        deliveries.append(RewardDelivery(user_id, "DISCOUNT", f"🎉 بابت {milestone * 5} دعوت، یک کد تخفیف ۱۰٪ دریافت کردید.", code.code))
    return deliveries


async def referral_purchase_reward(session: AsyncSession, referrer_id: int | None) -> list[RewardDelivery]:
    if not referrer_id:
        return []
    qualified = int(
        await session.scalar(
            select(func.count(distinct(User.telegram_id)))
            .join(Order, Order.user_id == User.telegram_id)
            .where(User.referrer_id == referrer_id, Order.status == "APPROVED")
        )
        or 0
    )
    deliveries: list[RewardDelivery] = []
    ten_gb = await session.scalar(select(Product).where(Product.volume_gb == 10).order_by(Product.id))
    if ten_gb is None:
        return deliveries
    for milestone in range(1, qualified // 3 + 1):
        existing = await session.scalar(select(RewardGrant).where(RewardGrant.user_id == referrer_id, RewardGrant.kind == "PURCHASE_LINK", RewardGrant.milestone == milestone))
        if existing:
            continue
        grant = RewardGrant(user_id=referrer_id, kind="PURCHASE_LINK", milestone=milestone, status="PENDING")
        session.add(grant)
        await session.flush()
        item = await _consume_inventory(session, ten_gb.id, referrer_id, None, "REFERRAL_REWARD")
        if item:
            grant.status = "DELIVERED"
            grant.payload = item.access_link
            grant.delivered_at = utcnow()
            deliveries.append(RewardDelivery(referrer_id, "LINK", "🎉 تبریک! سه نفر از دعوت‌های شما خرید موفق داشتند و جایزه ۱۰ گیگ فعال شد.", item.access_link))
    return deliveries


async def fulfill_pending_rewards(session: AsyncSession) -> list[RewardDelivery]:
    ten_gb = await session.scalar(select(Product).where(Product.volume_gb == 10).order_by(Product.id))
    if ten_gb is None:
        return []
    grants = (
        await session.scalars(
            select(RewardGrant)
            .where(RewardGrant.kind == "PURCHASE_LINK", RewardGrant.status == "PENDING")
            .order_by(RewardGrant.id)
            .with_for_update(skip_locked=True)
        )
    ).all()
    deliveries: list[RewardDelivery] = []
    for grant in grants:
        item = await _consume_inventory(session, ten_gb.id, grant.user_id, None, "REFERRAL_REWARD")
        if not item:
            break
        grant.status = "DELIVERED"
        grant.payload = item.access_link
        grant.delivered_at = utcnow()
        deliveries.append(RewardDelivery(grant.user_id, "LINK", "🎉 جایزه ۱۰ گیگ دعوت شما آماده و فعال شد.", item.access_link))
    return deliveries


async def find_user(session: AsyncSession, query_text: str) -> User | None:
    value = query_text.strip().lstrip("@")
    if value.isdigit():
        return await session.get(User, int(value))
    return await session.scalar(select(User).where(func.lower(User.username) == value.lower()))


async def user_stats(session: AsyncSession, user_id: int) -> dict[str, int]:
    orders = int(await session.scalar(select(func.count(Order.id)).where(Order.user_id == user_id, Order.status == "APPROVED")) or 0)
    volume = int(
        await session.scalar(
            select(func.coalesce(func.sum(Product.volume_gb), 0))
            .join(Order, Order.product_id == Product.id)
            .where(Order.user_id == user_id, Order.status == "APPROVED")
        )
        or 0
    )
    spent = int(await session.scalar(select(func.coalesce(func.sum(Order.final_price), 0)).where(Order.user_id == user_id, Order.status == "APPROVED")) or 0)
    balance = await wallet_balance(session, user_id)
    invites = int(await session.scalar(select(func.count(User.telegram_id)).where(User.referrer_id == user_id)) or 0)
    return {"orders": orders, "volume": volume, "spent": spent, "balance": balance, "invites": invites}


async def create_ticket(session: AsyncSession, user_id: int, subject: str, message: str) -> Ticket:
    ticket = Ticket(user_id=user_id, subject=subject[:180], status="OPEN")
    session.add(ticket)
    await session.flush()
    session.add(TicketMessage(ticket_id=ticket.id, sender_id=user_id, is_admin=False, text=message))
    return ticket


async def add_ticket_message(
    session: AsyncSession, ticket_id: int, sender_id: int, is_admin: bool, text: str
) -> Ticket | None:
    ticket = await session.scalar(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
    if not ticket or ticket.status == "CLOSED":
        return None
    session.add(TicketMessage(ticket_id=ticket.id, sender_id=sender_id, is_admin=is_admin, text=text))
    ticket.updated_at = utcnow()
    return ticket
