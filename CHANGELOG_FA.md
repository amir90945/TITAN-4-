# تغییرات نسخه 6.1.0

- رفع Crash در نبود `DATABASE_URL`
- شناسایی خودکار چند نوع متغیر اتصال PostgreSQL
- ساخت URL از متغیرهای `PG*` در صورت نیاز
- SQLite ایمنی برای آنلاین‌شدن فوری
- پشتیبانی از `SQLITE_PATH` برای Railway Volume
- اضافه‌شدن `REQUIRE_POSTGRES` برای اجبار اتصال PostgreSQL
- اصلاح Permission مسیر `/app/data` در Dockerfile
- لاگ دقیق منبع و پایداری دیتابیس
- راهنمای اختصاصی `FIX_DATABASE_CRASH_FA.md`

# تغییرات نسخه 6.0.0

- بازنویسی کامل ساختار پروژه
- استفاده از نسخه منتشرشده `aiogram 3.28.2`
- حذف Healthcheck اجباری Railway برای جلوگیری از ماندن روی Deploying
- اضافه‌شدن وب‌سرور تشخیصی اختیاری `/health` و `/ready`
- Retry اتصال PostgreSQL هنگام Startup
- لاگ‌های واضح برای Variables، Database و Telegram
- بازنویسی تراکنش خرید کیف پول
- جلوگیری از ثبت Order ناقص هنگام تمام‌شدن موجودی
- جلوگیری از تأیید دوباره فیش شارژ و خرید
- اصلاح ثبت Referral در اولین `/start`
- پنل کامل مدیریت و پیام خصوصی کاربران
- اسکریپت `doctor.py` برای تشخیص خطای Railway
- Smoke Test کامل چرخه شارژ، خرید کیف پول و خرید کارت
