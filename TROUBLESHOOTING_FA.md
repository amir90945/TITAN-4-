# رفع خطاهای Railway

## Deploy روی Building می‌ماند یا Build Failed می‌شود

Deploy Logs را از ابتدای بخش Build بخوانید.

### خطای No matching distribution found

نسخه قبلی پروژه از `aiogram==3.29.0` استفاده می‌کرد. نسخه جدید از نسخه منتشرشده و قابل نصب `aiogram==3.28.2` استفاده می‌کند.

اطمینان پیدا کنید `requirements.txt` جدید در ریشه Repository است و Railway از Commit جدید Build می‌گیرد.

### Dockerfile پیدا نمی‌شود

در ریشه Repository باید فایل زیر وجود داشته باشد:

```text
Dockerfile
```

Root Directory در Railway باید خالی باشد، مگر اینکه عمداً فایل‌ها را داخل یک Subdirectory گذاشته باشید.

## Deploy روی Deploying می‌ماند

1. Settings سرویس را باز کنید.
2. Healthcheck Path را خالی کنید.
3. مطمئن شوید نسخه جدید `railway.toml` در Repository است.
4. Redeploy بزنید.

نسخه جدید Healthcheck اجباری ندارد.

## وضعیت Crashed یا Restarting

Deploy Logs را ببینید. خطاهای این پروژه با یکی از پیام‌های واضح زیر شروع می‌شوند.

### BOT_TOKEN is missing

Variable با نام دقیق `BOT_TOKEN` وجود ندارد.

### BOT_TOKEN format is invalid

توکن کامل BotFather را وارد کنید. توکن معمولاً شامل `:` است.

### Unauthorized / TelegramUnauthorizedError

توکن اشتباه، منقضی یا Revoke شده است. از BotFather توکن جدید بگیرید.

### Conflict: terminated by other getUpdates request

بیش از یک Process با همان Bot Token اجراست:

- Replica را روی ۱ بگذارید.
- سرویس قدیمی Railway را Stop/Delete کنید.
- اجرای محلی ربات را ببندید.
- هاست قبلی مثل Render/Replit/VPS را خاموش کنید.

### DATABASE_URL is missing

این همان خطایی است که در تصویر گزارش‌شده دیده می‌شود. در نسخه ۶.۱ این خطا دیگر باعث Crash نمی‌شود؛ ربات با SQLite ایمنی بالا می‌آید و در Logs هشدار می‌دهد.

برای نگهداری دائمی اطلاعات همچنان این کارها را انجام دهید:

1. داخل پروژه Railway یک PostgreSQL بسازید.
2. وارد Variables سرویس ربات شوید.
3. `Add Reference Variable` را بزنید.
4. از سرویس PostgreSQL متغیر `DATABASE_URL` را انتخاب کنید.
5. Redeploy بزنید.

اگر فقط می‌خواهید ربات فوراً آنلاین شود، نسخه ۶.۱ را Deploy کنید و `REQUIRE_POSTGRES` را خالی یا `false` نگه دارید.

### unresolved Railway reference

عبارت `${{Postgres.DATABASE_URL}}` به‌صورت متن ساده ثبت شده یا نام سرویس اشتباه است. Variable را حذف و از منوی Add Reference Variable دوباره انتخاب کنید.

### Could not connect to the database

- سرویس PostgreSQL باید Deploy شده باشد.
- `DATABASE_URL` باید Reference Variable باشد.
- از `DATABASE_PUBLIC_URL` استفاده نکنید.
- Staged Changes را Deploy کنید.

## ربات Active است ولی جواب نمی‌دهد

در Deploy Logs دنبال این خط بگردید:

```text
BOT ONLINE - long polling started
```

اگر وجود ندارد، چند خط قبل از آن خطا را بخوانید.

اگر وجود دارد:

1. داخل تلگرام `/start` بزنید.
2. Bot را Block نکرده باشید.
3. مطمئن شوید توکن مربوط به همان Username است.
4. سرویس دیگری با همان توکن اجرا نباشد.

## دستور /admin کار نمی‌کند

- `ADMIN_IDS` باید آیدی عددی باشد، نه Username.
- ادمین باید ابتدا `/start` بزند.
- بعد `/admin` را اجرا کند.
- بعد از تغییر `ADMIN_IDS` باید Deploy جدید کامل شود.

## قیمت یا بسته قابل خرید نیست

هر بسته فقط زمانی قابل خرید است که:

- فعال باشد.
- قیمت بزرگ‌تر از صفر داشته باشد.
- حداقل یک لینک مصرف‌نشده در انبار داشته باشد.

## پرداخت کیف پول انجام نمی‌شود

موارد زیر بررسی می‌شوند:

- موجودی کیف پول کافی باشد.
- بسته موجودی لینک داشته باشد.
- کد تخفیف معتبر و متعلق به کاربر باشد.
- بسته فعال و قیمت‌گذاری شده باشد.

در صورت شکست، هیچ مبلغی از کیف پول کم نمی‌شود.

## اجرای ابزار Doctor در Railway

از Railway Shell یا اجرای محلی Repository:

```bash
python scripts/doctor.py
```

برای بررسی Telegram:

```bash
python scripts/doctor.py --telegram
```

کدهای خروج:

- `0`: موفق
- `2`: خطای Variables
- `3`: خطای Database
- `4`: خطای Telegram Token/Network

## پاک‌کردن دیتابیس

در محیط واقعی بدون Backup دیتابیس را پاک نکنید. برای شروع کاملاً تازه، امن‌ترین روش ساخت یک PostgreSQL جدید و اتصال Reference Variable جدید است.
