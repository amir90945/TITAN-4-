from __future__ import annotations

import argparse
import asyncio
import compileall
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def build_check() -> int:
    import aiogram
    import aiohttp
    import asyncpg
    import sqlalchemy

    from app.handlers import admin as admin_handlers
    from app.handlers import user as user_handlers

    _ = (admin_handlers, user_handlers)
    ok = compileall.compile_dir(ROOT / "app", quiet=1)
    if not ok:
        print("ERROR: Python compilation failed")
        return 1
    print(f"aiogram={aiogram.__version__}")
    print(f"SQLAlchemy={sqlalchemy.__version__}")
    print(f"aiohttp={aiohttp.__version__}")
    print(f"asyncpg={asyncpg.__version__}")
    print("imports=ok")
    print("compile=ok")
    return 0


async def runtime_check(check_telegram: bool) -> int:
    from aiogram import Bot
    from sqlalchemy import text

    from app.config import Config
    from app.database import create_engine

    try:
        config = Config.from_env()
    except Exception as exc:
        print(f"CONFIG_ERROR: {type(exc).__name__}: {exc}")
        return 2

    print(f"environment={config.environment}")
    print(f"admins={len(config.admin_ids)}")
    print(f"database_driver={config.database_url.split(':', 1)[0]}")
    print(f"database_source={config.database_source}")
    print(f"database_persistent={config.database_persistent}")

    engine = create_engine(config.database_url)
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        print("database=ok")
    except Exception as exc:
        print(f"DATABASE_ERROR: {type(exc).__name__}: {exc}")
        return 3
    finally:
        await engine.dispose()

    if check_telegram:
        bot = Bot(config.bot_token)
        try:
            me = await bot.get_me()
            print(f"telegram=ok @{me.username} id={me.id}")
        except Exception as exc:
            print(f"TELEGRAM_ERROR: {type(exc).__name__}: {exc}")
            return 4
        finally:
            await bot.session.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and Railway environment diagnostics")
    parser.add_argument("--build", action="store_true", help="Check imports and Python compilation only")
    parser.add_argument("--telegram", action="store_true", help="Also call Telegram getMe")
    args = parser.parse_args()
    if args.build:
        raise SystemExit(build_check())
    raise SystemExit(asyncio.run(runtime_check(args.telegram)))


if __name__ == "__main__":
    main()
