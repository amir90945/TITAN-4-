# راه‌اندازی قدم‌به‌قدم روی Railway

این فایل تمام تنظیمات لازم داخل سایت Railway را توضیح می‌دهد.

## ۱. آماده‌کردن GitHub

1. فایل ZIP پروژه را Extract کنید.
2. یک Repository جدید در GitHub بسازید.
3. **محتویات داخل پوشه** را در ریشه Repository قرار دهید.
4. در صفحه اصلی Repository باید این فایل‌ها دیده شوند:

```text
app/
scripts/
Dockerfile
railway.toml
requirements.txt
README.md
```

نباید یک پوشه اضافی مثل `telegram_vpn_shop_bot/...` بالای این فایل‌ها وجود داشته باشد.

## ۲. ساخت پروژه Railway

1. وارد Railway شوید.
2. گزینه `New Project` را بزنید.
3. `Deploy from GitHub repo` را انتخاب کنید.
4. Repository پروژه را انتخاب کنید.
5. اگر Deploy اولیه بدون Variables خطا داد طبیعی است؛ مرحله‌های بعد را انجام دهید.

## ۳. افزودن PostgreSQL

1. در Project Canvas روی `+ New` بزنید.
2. `Database` و سپس `PostgreSQL` را انتخاب کنید.
3. صبر کنید سرویس Postgres ساخته شود.

برای محیط واقعی PostgreSQL پیشنهاد می‌شود. نسخه ۶.۱ بدون `DATABASE_URL` هم بالا می‌آید، اما در آن حالت از SQLite ایمنی داخل کانتینر استفاده می‌کند که ممکن است بعد از Redeploy پاک شود.

## ۴. افزودن Variables سرویس ربات

روی سرویس ربات کلیک کنید و وارد تب `Variables` شوید.

### BOT_TOKEN

```env
BOT_TOKEN=123456789:AA...
```

توکن را از `@BotFather` بگیرید. فاصله، کوتیشن و متن اضافه وارد نکنید.

### ADMIN_IDS

```env
ADMIN_IDS=123456789
```

فقط آیدی عددی Telegram. برای چند ادمین:

```env
ADMIN_IDS=123456789,987654321
```

Username ادمین در این متغیر قابل قبول نیست.

### STORE_NAME

```env
STORE_NAME=NOVA VPN
```

### SUPPORT_USERNAME — اختیاری

```env
SUPPORT_USERNAME=my_support
```

علامت `@` لازم نیست.

### DATABASE_URL — برای ماندگاری اطلاعات بسیار مهم

نبودن این متغیر در نسخه ۶.۱ دیگر باعث Crash نمی‌شود، اما ربات با دیتابیس موقت SQLite بالا می‌آید. برای نگهداری دائمی سفارش‌ها، کیف پول و لینک‌ها این متغیر را اضافه کنید. آن را دستی تایپ نکنید:

1. در Variables سرویس ربات روی `Add Reference Variable` بزنید.
2. سرویس PostgreSQL را انتخاب کنید.
3. متغیر `DATABASE_URL` را انتخاب کنید.

در نهایت Railway مقدار مرجع مشابه زیر ایجاد می‌کند:

```env
DATABASE_URL=${{Postgres.DATABASE_URL}}
```

نام سرویس دیتابیس ممکن است به‌جای `Postgres` چیز دیگری باشد. انتخاب از منوی Reference Variable مطمئن‌ترین روش است.

### Variables اختیاری

```env
STARTUP_RETRIES=12
STARTUP_RETRY_DELAY=5
```

متغیر `PORT` را دستی نسازید؛ Railway آن را تزریق می‌کند.

## ۵. تنظیمات Build

فایل `railway.toml` و `Dockerfile` تمام تنظیمات Build را داخل Repository دارند.

در Railway:

- Root Directory: خالی
- Builder: Dockerfile
- Dockerfile Path: `Dockerfile`
- Start Command: از `railway.toml` خوانده می‌شود

فرمان اجرا:

```text
python -u -m app.main
```

## ۶. تنظیمات Deploy

در Settings سرویس ربات:

- Replica: دقیقاً `1`
- Cron Schedule: خالی
- Serverless/App Sleeping: خاموش یا حالت Persistent
- Healthcheck Path: خالی
- Restart Policy: On Failure
- Root Directory: خالی

### چرا Replica باید ۱ باشد؟

Long Polling تلگرام فقط با یک Process برای هر Bot Token مجاز است. دو Replica یا دو سرویس با یک توکن باعث خطای Conflict می‌شوند.

### چرا Healthcheck خالی است؟

این ربات Background Worker است. اگر Healthcheck اجباری باشد، Railway تا دریافت HTTP 200 Deploy را Active نمی‌کند. برای جلوگیری از گیرکردن روی Deploying، Healthcheck در Config حذف شده است.

## ۷. اعمال تغییرها

بعد از ثبت Variables:

1. روی `Deploy` یا `Redeploy` بزنید.
2. وارد `Deployments` شوید.
3. آخرین Deployment را باز کنید.
4. `Deploy Logs` را بررسی کنید.

لاگ موفق:

```text
Starting VPN Shop Bot version 6.1.0
Configuration loaded
Diagnostic HTTP server listening
Database connection established and schema initialized
Telegram authentication successful
BOT ONLINE - long polling started
```

## ۸. فعال‌سازی فروشگاه

بعد از آنلاین‌شدن:

1. در تلگرام `/start` بزنید.
2. با آیدی ثبت‌شده در `ADMIN_IDS` دستور `/admin` را اجرا کنید.
3. شماره کارت و صاحب کارت را ثبت کنید.
4. قیمت بسته‌ها را وارد کنید.
5. لینک‌های هر دسته را وارد کنید.
6. یک خرید آزمایشی انجام دهید.

## ۹. Domain عمومی — اختیاری

برای عملکرد ربات به Domain نیاز ندارید. Long Polling از داخل سرویس به Telegram متصل می‌شود.

اگر Domain بسازید، این مسیرها قابل مشاهده‌اند:

```text
/health
/ready
```

- `/health`: Process اجراست.
- `/ready`: دیتابیس و تلگرام آماده‌اند.

## ۱۰. تغییر توکن یا Variables

هر بار Variable را تغییر می‌دهید، Railway یک Deploy جدید ایجاد می‌کند. بعد از تغییر توکن بررسی کنید سرویس دیگری با توکن قبلی/جدید در حال Polling نباشد.


## ۱۱. حالت اضطراری بدون PostgreSQL

اگر فقط می‌خواهید ربات سریع آنلاین شود، وجود این سه متغیر کافی است:

```env
BOT_TOKEN=...
ADMIN_IDS=...
STORE_NAME=...
```

در Deploy Logs این هشدار دیده می‌شود:

```text
DATABASE_URL was not configured ... SQLite ... data may be lost after a Railway redeploy
```

ربات در این حالت کار می‌کند، اما برای فروش واقعی حتماً PostgreSQL را طبق مرحله ۳ و ۴ متصل کنید. برای اجبار PostgreSQL می‌توانید بعداً این متغیر را فعال کنید:

```env
REQUIRE_POSTGRES=true
```

تا زمانی که اتصال PostgreSQL درست نشده، این متغیر را `true` نکنید.
