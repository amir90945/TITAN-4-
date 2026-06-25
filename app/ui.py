from __future__ import annotations

from html import escape


def money(value: int) -> str:
    return f"{int(value):,} تومان"


def panel(title: str, body: str, footer: str | None = None) -> str:
    text = f"<b>{escape(title)}</b>\n\n{body.strip()}"
    if footer:
        text += f"\n\n<blockquote>{footer}</blockquote>"
    return text


def user_label(user_id: int, username: str | None, full_name: str = "") -> str:
    username_text = f"@{escape(username)}" if username else "بدون نام کاربری"
    name_text = escape(full_name or "کاربر")
    return f"{name_text} | {username_text} | <code>{user_id}</code>"


HOME_TEXT = panel(
    "🚀 فروشگاه سرویس اینترنت",
    "از منوی زیر خرید، کیف پول، سفارش‌ها، کدهای تخفیف و پشتیبانی را مدیریت کنید.\n\n"
    "⚡ خرید با کیف پول: تحویل خودکار\n"
    "🧾 کارت‌به‌کارت: تحویل پس از تأیید فیش\n"
    "🎁 دعوت دوستان: جایزه و تخفیف",
    "برای بازگشت به این صفحه در هر زمان /start را بزنید.",
)


ADMIN_TEXT = panel(
    "🛡 داشبورد مدیریت",
    "مدیریت بسته‌ها، لینک‌ها، سفارش‌ها، کیف پول، کاربران، تخفیف‌ها و تیکت‌ها از این بخش انجام می‌شود.",
)
