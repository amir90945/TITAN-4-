# ربات فروش VPN — نسخه Railway v6.1

این پروژه از ابتدا برای اجرای مستقیم روی **GitHub + Railway + PostgreSQL** نوشته شده است. ربات با Long Polling اجرا می‌شود، بنابراین فقط یک Replica باید فعال باشد.

## امکانات

### کاربر
- خرید بسته‌های پیش‌فرض ۱۰، ۲۰، ۳۰، ۵۰، ۱۰۰ و ۲۰۰ گیگ
- امکان اضافه‌شدن بسته‌های جدید توسط ادمین
- پرداخت کارت‌به‌کارت و ارسال تصویر فیش
- پرداخت فوری از کیف پول و دریافت خودکار لینک
- شارژ کیف پول با مبلغ دلخواه و تأیید فیش توسط ادمین
- نمایش سفارش‌ها و لینک‌های تحویل‌شده
- کدهای تخفیف شخصی با اعتبار ۳۰ روز
- سیستم دعوت و لینک اختصاصی
- کد تخفیف ۱۰٪ به‌ازای هر ۵ دعوت
- جایزه لینک ۱۰ گیگ به‌ازای هر ۳ دعوت دارای خرید موفق
- سیستم کامل تیکت و ادامه گفت‌وگو
- دکمه بازگشت در تمام مراحل اصلی

### ادمین
- داشبورد آماری
- قیمت‌گذاری و فعال/غیرفعال‌کردن بسته‌ها
- ساخت بسته سفارشی با حجم و قیمت دلخواه
- انبار لینک جدا برای هر بسته
- تأیید یا رد فیش خرید
- تأیید یا رد فیش شارژ کیف پول
- جست‌وجوی کاربر با آیدی عددی یا `@username`
- نمایش تعداد خرید، مجموع حجم، مبلغ خرید و کیف پول هر کاربر
- ارسال پیام خصوصی، عکس یا فایل برای کاربر
- ساخت کدهای تخفیف ۵، ۱۰، ۱۵، ۲۰ و ۲۵ درصد
- ارسال تخفیف برای کاربر مشخص یا تصادفی
- مشاهده کدهای هر کاربر
- مدیریت تیکت‌ها و پاسخ مستقیم
- تنظیم شماره کارت و نام صاحب کارت

## ساختار پروژه

```text
app/
  handlers/
    admin.py
    user.py
  config.py
  database.py
  health.py
  keyboards.py
  main.py
  middleware.py
  models.py
  services.py
  states.py
  ui.py
scripts/
  doctor.py
  smoke_test.py
Dockerfile
railway.toml
requirements.txt
.env.example
RAILWAY_SETUP_FA.md
TROUBLESHOOTING_FA.md
DEPLOY_CHECKLIST_FA.md
MIGRATION_FA.md
```

## اجرای محلی

Python 3.12 پیشنهاد می‌شود.

```bash
python -m venv .venv
```

Linux/macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

نصب وابستگی‌ها:

```bash
python -m pip install -r requirements.txt
cp .env.example .env
```

سپس `BOT_TOKEN` و `ADMIN_IDS` را در `.env` وارد کنید و اجرا کنید:

```bash
python -m app.main
```

برای تست کامل دیتابیس و چرخه خرید:

```bash
python scripts/smoke_test.py
```

برای بررسی متغیرها و دیتابیس:

```bash
python scripts/doctor.py
```

برای بررسی دیتابیس و توکن تلگرام:

```bash
python scripts/doctor.py --telegram
```

## اجرای Railway

راهنمای کامل در فایل [RAILWAY_SETUP_FA.md](RAILWAY_SETUP_FA.md) قرار دارد.

متغیرهای ضروری برای آنلاین‌شدن:

```env
BOT_TOKEN=توکن واقعی BotFather
ADMIN_IDS=آیدی عددی ادمین
STORE_NAME=نام فروشگاه
```

متغیر پیشنهادی برای نگهداری دائمی اطلاعات:

```env
DATABASE_URL=Reference Variable از سرویس PostgreSQL
```

اگر این متغیر فراموش شود، ربات دیگر Crash نمی‌کند و با SQLite ایمنی اجرا می‌شود؛ اما اطلاعات آن ممکن است با Redeploy از بین برود.

### نکته مهم درباره Healthcheck

این پروژه عمداً در `railway.toml` هیچ `healthcheckPath` اجباری ندارد. ربات تلگرام یک Background Worker با Long Polling است و برای آنلاین‌شدن به دامنه عمومی یا Healthcheck نیاز ندارد. حذف Healthcheck باعث می‌شود Railway منتظر پاسخ HTTP نماند و وضعیت Deploy روی `Deploying` گیر نکند.

بااین‌حال یک وب‌سرور تشخیصی روی `PORT` اجرا می‌شود:

- `/health` همیشه وضعیت اجرای Process را نشان می‌دهد.
- `/ready` وضعیت واقعی اتصال دیتابیس و تلگرام را نشان می‌دهد.

ساخت Domain عمومی اختیاری است و برای کارکرد ربات لازم نیست.

## لاگ اجرای موفق

در Deploy Logs باید این پیام‌ها را ببینید:

```text
Starting VPN Shop Bot version 6.1.0
Diagnostic HTTP server listening on 0.0.0.0:PORT
Database connection established and schema initialized
Telegram authentication successful: @BOT_USERNAME
BOT ONLINE - long polling started
```

اگر خطایی وجود داشته باشد، برنامه با پیام دقیق خارج می‌شود و Railway طبق Restart Policy دوباره آن را اجرا می‌کند.

## امنیت و پایداری

- توکن و اطلاعات دیتابیس داخل کد ذخیره نمی‌شوند.
- خرید کیف پول، کسر موجودی و مصرف لینک در یک تراکنش انجام می‌شود.
- یک لینک دو بار فروخته نمی‌شود.
- یک فیش شارژ دو بار تأیید نمی‌شود.
- کد تخفیف در پرداخت کارت رزرو و هنگام رد یا لغو آزاد می‌شود.
- فقط یک Replica مجاز است؛ چند Polling Process با یک Bot Token باعث Conflict تلگرام می‌شود.
- دیتابیس تولید بهتر است PostgreSQL Railway باشد. اگر `DATABASE_URL` جا افتاده باشد، نسخه ۶.۱ برای جلوگیری از Crash با SQLite ایمنی بالا می‌آید؛ این حالت بدون Volume پایدار نیست.

## دیتابیس نسخه‌های قبلی

برای جلوگیری از ناسازگاری Schema، نسخه ۶ از جدول‌های مستقل با پیشوند `v6_` استفاده می‌کند. جزئیات در [MIGRATION_FA.md](MIGRATION_FA.md) آمده است.

## بعد از اولین اجرا

1. با اکانت ادمین `/start` را بزنید.
2. `/admin` را اجرا کنید.
3. از «تنظیمات کارت» شماره کارت و نام صاحب کارت را ثبت کنید.
4. وارد «بسته‌ها و قیمت‌ها» شوید و قیمت‌ها را وارد کنید.
5. وارد «انبار لینک‌ها» شوید و برای هر بسته لینک اضافه کنید.
6. با یک اکانت آزمایشی خرید و شارژ کیف پول را تست کنید.
