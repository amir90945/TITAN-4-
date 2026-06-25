# چک‌لیست سریع Deploy

## GitHub

- [ ] فایل‌ها از ZIP خارج شده‌اند.
- [ ] `Dockerfile` در ریشه Repository است.
- [ ] `railway.toml` در ریشه Repository است.
- [ ] `requirements.txt` شامل `aiogram==3.28.2` است.
- [ ] پوشه `app` در ریشه دیده می‌شود.
- [ ] فایل `.env` و توکن داخل GitHub آپلود نشده است.

## Railway Project

- [ ] یک سرویس GitHub برای ربات ساخته شده است.
- [ ] برای محیط واقعی یک سرویس PostgreSQL ساخته شده است. (نبود آن دیگر باعث Crash نمی‌شود، ولی داده‌ها پایدار نیستند.)
- [ ] Root Directory خالی است.
- [ ] Replica دقیقاً ۱ است.
- [ ] Cron Schedule خالی است.
- [ ] Healthcheck Path خالی است.
- [ ] Serverless/App Sleeping غیرفعال است.

## Variables ربات

- [ ] `BOT_TOKEN`
- [ ] `ADMIN_IDS`
- [ ] `STORE_NAME`
- [ ] `DATABASE_URL` از طریق Add Reference Variable برای ماندگاری اطلاعات
- [ ] `PORT` دستی ساخته نشده است.

## Deploy Logs

- [ ] خطای `DATABASE_URL is missing` وجود ندارد.
- [ ] `Database connection established and schema initialized`
- [ ] `Telegram authentication successful`
- [ ] `BOT ONLINE - long polling started`

## Telegram

- [ ] ادمین `/start` زده است.
- [ ] ادمین `/admin` زده است.
- [ ] شماره کارت تنظیم شده است.
- [ ] قیمت بسته‌ها تنظیم شده است.
- [ ] موجودی لینک اضافه شده است.
- [ ] خرید کارت‌به‌کارت تست شده است.
- [ ] شارژ و خرید کیف پول تست شده است.
