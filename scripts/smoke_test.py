from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.database import create_engine, create_session_factory, initialize_database  # noqa: E402
from app.models import DiscountCode, InventoryItem, Order, Product, Wallet, WalletTopup, WalletTransaction  # noqa: E402
from app.services import (  # noqa: E402
    approve_card_order,
    approve_topup,
    create_card_order,
    create_discount,
    create_topup,
    purchase_with_wallet,
    referral_invite_reward,
    referral_purchase_reward,
    submit_order_receipt,
    submit_topup_receipt,
    upsert_user,
)


async def run() -> None:
    with tempfile.TemporaryDirectory() as temp:
        db_path = Path(temp) / "smoke.db"
        engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
        sessions = create_session_factory(engine)
        await initialize_database(engine, sessions)

        async with sessions() as session:
            async with session.begin():
                await upsert_user(session, 1001, "buyer", "Buyer")
                product = await session.scalar(select(Product).where(Product.volume_gb == 10))
                assert product is not None
                product.price_toman = 100_000
                session.add_all(
                    [
                        InventoryItem(product_id=product.id, access_link="vless://wallet-link"),
                        InventoryItem(product_id=product.id, access_link="vless://card-link"),
                    ]
                )
                code = await create_discount(session, 10, 1001)
                topup = await create_topup(session, 1001, 200_000)
                await upsert_user(session, 2000, "referrer", "Referrer")
                for invited_id in range(2001, 2006):
                    await upsert_user(session, invited_id, f"u{invited_id}", f"User {invited_id}", 2000)
                invite_rewards = await referral_invite_reward(session, 2000)
                assert len(invite_rewards) == 1 and invite_rewards[0].payload
                topup_id = topup.id
                product_id = product.id
                code_text = code.code

        async with sessions() as session:
            async with session.begin():
                submitted = await submit_topup_receipt(session, topup_id, 1001, "photo-topup")
                assert submitted is not None

        topup_result = await approve_topup(sessions, topup_id, 999)
        assert topup_result.ok and topup_result.balance_after == 200_000
        duplicate_topup = await approve_topup(sessions, topup_id, 999)
        assert not duplicate_topup.ok

        wallet_result = await purchase_with_wallet(sessions, 1001, product_id, code_text)
        assert wallet_result.ok
        assert wallet_result.link == "vless://wallet-link"
        assert wallet_result.final_price == 90_000
        assert wallet_result.balance_after == 110_000

        async with sessions() as session:
            async with session.begin():
                order = await create_card_order(session, 1001, product_id, None)
                order_id = order.id

        async with sessions() as session:
            async with session.begin():
                submitted_order = await submit_order_receipt(session, order_id, 1001, "photo-order")
                assert submitted_order is not None

        card_result = await approve_card_order(sessions, order_id, 999)
        assert card_result.ok and card_result.link == "vless://card-link"
        duplicate_order = await approve_card_order(sessions, order_id, 999)
        assert not duplicate_order.ok

        async with sessions() as session:
            async with session.begin():
                session.add(InventoryItem(product_id=product_id, access_link="vless://reward-link"))
                for invited_id in (2001, 2002, 2003):
                    session.add(
                        Order(
                            user_id=invited_id,
                            product_id=product_id,
                            base_price=100_000,
                            discount_amount=0,
                            final_price=100_000,
                            payment_method="CARD",
                            status="APPROVED",
                        )
                    )
                purchase_rewards = await referral_purchase_reward(session, 2000)
                assert len(purchase_rewards) == 1
                assert purchase_rewards[0].payload == "vless://reward-link"

        async with sessions() as session:
            wallet = await session.get(Wallet, 1001)
            topup = await session.get(WalletTopup, topup_id)
            order = await session.get(Order, order_id)
            code = await session.scalar(select(DiscountCode).where(DiscountCode.code == code_text))
            txs = (await session.scalars(select(WalletTransaction).where(WalletTransaction.user_id == 1001).order_by(WalletTransaction.id))).all()
            used = (await session.scalars(select(InventoryItem).where(InventoryItem.used.is_(True)))).all()
            assert wallet and wallet.balance_toman == 110_000
            assert topup and topup.status == "APPROVED"
            assert order and order.status == "APPROVED"
            assert code and code.status == "USED"
            assert [tx.amount_toman for tx in txs] == [200_000, -90_000]
            assert len(used) == 3

        await engine.dispose()
    print("smoke test passed")


if __name__ == "__main__":
    asyncio.run(run())
