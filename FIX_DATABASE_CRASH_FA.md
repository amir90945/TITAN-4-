# رفع قطعی خطای DATABASE_URL و Crash

خطای دیده‌شده:

```text
RuntimeError: DATABASE_URL is missing
```

## علت

سرویس ربات متغیر اتصال دیتابیس را از سرویس PostgreSQL دریافت نکرده است. نسخه قبلی در این وضعیت عمداً متوقف می‌شد.

## اصلاح انجام‌شده در نسخه ۶.۱

- نبودن `DATABASE_URL` دیگر باعث Crash نمی‌شود.
- برنامه ابتدا `DATABASE_URL`، سپس `DATABASE_PRIVATE_URL` و `DATABASE_PUBLIC_URL` را بررسی می‌کند.
- اگر متغیرهای جداگانه `PGHOST`، `PGUSER`، `PGPASSWORD` و `PGDATABASE` وجود داشته باشند، URL اتصال را خودکار می‌سازد.
- اگر هیچ اتصال PostgreSQL پیدا نشود، ربات با SQLite ایمنی در `/app/data/vpn_shop.db` بالا می‌آید.
- Dockerfile دسترسی نوشتن به `/app/data` را برای کاربر برنامه تنظیم می‌کند.
- در Logs نوع دیتابیس، منبع تنظیم و پایداربودن آن نمایش داده می‌شود.

## راه‌حل پیشنهادی و دائمی در Railway

1. در Project یک سرویس PostgreSQL اضافه کنید.
2. سرویس ربات را باز کنید.
3. به بخش Variables بروید.
4. گزینه `Add Reference Variable` را انتخاب کنید.
5. سرویس PostgreSQL و سپس `DATABASE_URL` را انتخاب کنید.
6. تغییرها را Deploy یا Redeploy کنید.

متغیر را به‌شکل متن خام `${{Postgres.DATABASE_URL}}` کپی نکنید؛ از منوی Reference Variable انتخاب کنید.

## راه‌اندازی فوری بدون PostgreSQL

فقط این متغیرها را وارد کنید:

```env
BOT_TOKEN=توکن واقعی
ADMIN_IDS=آیدی عددی
STORE_NAME=نام فروشگاه
REQUIRE_POSTGRES=false
```

ربات آنلاین می‌شود، ولی دیتابیس SQLite داخل کانتینر ممکن است بعد از Redeploy پاک شود.

## استفاده از Railway Volume به‌جای PostgreSQL

در صورت استفاده از Volume، آن را روی `/data` Mount و این متغیر را اضافه کنید:

```env
SQLITE_PATH=/data/vpn_shop.db
```

PostgreSQL برای فروش واقعی همچنان انتخاب مطمئن‌تری است.

## لاگ صحیح در حالت SQLite ایمنی

```text
Configuration loaded: ... database_source=railway-safety-fallback persistent=False
DATABASE_URL was not configured ... SQLite ...
Database connection established and schema initialized
Telegram authentication successful
BOT ONLINE - long polling started
```

## لاگ صحیح در حالت PostgreSQL

```text
Configuration loaded: ... database_source=DATABASE_URL persistent=True
Database connection established and schema initialized
Telegram authentication successful
BOT ONLINE - long polling started
```
