from __future__ import annotations

from urllib.parse import quote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


MAIN_MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🛍 خرید سرویس"), KeyboardButton(text="💳 کیف پول")],
        [KeyboardButton(text="📦 سفارش‌های من"), KeyboardButton(text="🎟 کدهای من")],
        [KeyboardButton(text="🎁 دعوت و جایزه"), KeyboardButton(text="🛟 پشتیبانی")],
        [KeyboardButton(text="👤 حساب من")],
    ],
    resize_keyboard=True,
    input_field_placeholder="یک گزینه را انتخاب کنید…",
)


def inline(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
            for row in rows
        ]
    )


def back(target: str = "home", label: str = "⬅️ بازگشت") -> InlineKeyboardMarkup:
    return inline([[(label, f"nav:{target}")]])


def products_keyboard(products: list[tuple[int, str, int, int]]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for product_id, title, price, stock in products:
        status = "✅" if stock > 0 and price > 0 else "⛔️"
        builder.button(text=f"{status} {title} | {price:,} تومان | موجودی {stock}", callback_data=f"buy:p:{product_id}")
    builder.adjust(1)
    builder.row(InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home"))
    return builder.as_markup()


def payment_keyboard(product_id: int, has_code: bool) -> InlineKeyboardMarkup:
    code_flag = "1" if has_code else "0"
    return inline(
        [
            [("💳 پرداخت از کیف پول", f"buy:w:{product_id}:{code_flag}")],
            [("🧾 کارت‌به‌کارت", f"buy:c:{product_id}:{code_flag}")],
            [("⬅️ بازگشت به بسته‌ها", "nav:buy")],
        ]
    )


def receipt_review_keyboard(kind: str, item_id: int) -> InlineKeyboardMarkup:
    return inline(
        [[("✅ تأیید", f"adm:{kind}:ok:{item_id}"), ("❌ رد", f"adm:{kind}:no:{item_id}")]]
    )


def share_referral_keyboard(link: str) -> InlineKeyboardMarkup:
    share_url = f"https://t.me/share/url?url={quote(link)}&text={quote('با لینک من وارد شو و سرویس بگیر 🎁')}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📤 اشتراک‌گذاری لینک", url=share_url)],
            [InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home")],
        ]
    )


def admin_home_keyboard() -> InlineKeyboardMarkup:
    return inline(
        [
            [("📦 بسته‌ها و قیمت", "adm:products"), ("🔗 انبار لینک‌ها", "adm:stock")],
            [("🧾 سفارش‌های در انتظار", "adm:orders"), ("💳 فیش‌های کیف پول", "adm:topups")],
            [("👥 کاربران و پیام خصوصی", "adm:users"), ("🎟 کد تخفیف", "adm:discount")],
            [("🎫 تیکت‌ها", "adm:tickets"), ("⚙️ تنظیمات کارت", "adm:settings")],
            [("📊 آمار فروشگاه", "adm:stats")],
            [("🏠 منوی کاربر", "nav:home")],
        ]
    )
