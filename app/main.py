from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import suppress

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat

from app.config import APP_VERSION, Config
from app.database import create_engine, create_session_factory, wait_for_database
from app.handlers.admin import build_admin_router
from app.handlers.user import build_user_router
from app.health import RuntimeState, start_health_server

logger = logging.getLogger("vpn-shop")


async def configure_commands(bot: Bot, admin_ids: frozenset[int]) -> None:
    commands = [
        BotCommand(command="start", description="منوی اصلی"),
        BotCommand(command="buy", description="خرید سرویس"),
        BotCommand(command="wallet", description="کیف پول"),
        BotCommand(command="orders", description="سفارش‌های من"),
        BotCommand(command="codes", description="کدهای من"),
        BotCommand(command="referral", description="دعوت و جایزه"),
        BotCommand(command="support", description="پشتیبانی"),
        BotCommand(command="cancel", description="لغو عملیات جاری"),
    ]
    await bot.set_my_commands(commands)
    for admin_id in admin_ids:
        with suppress(Exception):
            await bot.set_my_commands(
                [*commands, BotCommand(command="admin", description="پنل مدیریت")],
                scope=BotCommandScopeChat(chat_id=admin_id),
            )


async def connect_telegram(bot: Bot, retries: int, delay_seconds: int):
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            await bot.delete_webhook(drop_pending_updates=False)
            return await bot.get_me()
        except TelegramUnauthorizedError:
            raise
        except Exception as exc:
            last_error = exc
            logger.warning("Telegram connection attempt %s/%s failed: %s", attempt, retries, exc)
            if attempt < retries:
                await asyncio.sleep(delay_seconds)
    raise RuntimeError("Could not connect to Telegram after all retries") from last_error


async def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    logger.info("Starting VPN Shop Bot version %s", APP_VERSION)
    config = Config.from_env()
    logger.info(
        "Configuration loaded: environment=%s admins=%s database_driver=%s database_source=%s persistent=%s",
        config.environment,
        len(config.admin_ids),
        config.database_url.split(":", 1)[0],
        config.database_source,
        config.database_persistent,
    )
    if not config.database_persistent:
        logger.warning(
            "DATABASE_URL was not configured. The bot will start with SQLite at /app/data, "
            "but data may be lost after a Railway redeploy. Add a PostgreSQL DATABASE_URL reference for persistence."
        )

    state = RuntimeState()
    health_runner = await start_health_server(config.port, state)
    logger.info("Diagnostic HTTP server listening on 0.0.0.0:%s", config.port)

    engine = create_engine(config.database_url)
    sessions = create_session_factory(engine)
    bot: Bot | None = None
    try:
        state.phase = "database"
        await wait_for_database(engine, sessions, config.startup_retries, config.startup_retry_delay)
        state.database_ready = True

        state.phase = "telegram"
        bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        me = await connect_telegram(bot, config.startup_retries, config.startup_retry_delay)
        state.telegram_ready = True
        state.bot_username = me.username or ""
        logger.info("Telegram authentication successful: @%s (%s)", me.username, me.id)

        dispatcher = Dispatcher(storage=MemoryStorage())
        dispatcher.include_router(build_admin_router(config, sessions))
        dispatcher.include_router(build_user_router(config, sessions))

        with suppress(Exception):
            await configure_commands(bot, config.admin_ids)

        state.phase = "polling"
        logger.info("BOT ONLINE - long polling started")
        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
            close_bot_session=False,
            handle_signals=True,
        )
    except Exception as exc:
        state.phase = "failed"
        state.last_error = f"{type(exc).__name__}: {exc}"
        logger.exception("Fatal startup/runtime error: %s", state.last_error)
        raise
    finally:
        state.phase = "stopping"
        if bot is not None:
            await bot.session.close()
        await engine.dispose()
        await health_runner.cleanup()
        logger.info("Shutdown complete")


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
