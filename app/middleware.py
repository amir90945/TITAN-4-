from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.services import upsert_user


class UserSyncMiddleware(BaseMiddleware):
    def __init__(self, sessions: async_sessionmaker) -> None:
        self.sessions = sessions

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        is_start_message = isinstance(event, Message) and bool(event.text) and event.text.startswith("/start")
        if tg_user is not None and not is_start_message:
            async with self.sessions() as session:
                async with session.begin():
                    await upsert_user(session, tg_user.id, tg_user.username, tg_user.full_name)
        return await handler(event, data)
