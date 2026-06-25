from __future__ import annotations

from dataclasses import dataclass

from aiohttp import web

from app.config import APP_VERSION


@dataclass(slots=True)
class RuntimeState:
    phase: str = "starting"
    bot_username: str = ""
    database_ready: bool = False
    telegram_ready: bool = False
    last_error: str = ""

    @property
    def ready(self) -> bool:
        return self.database_ready and self.telegram_ready and self.phase == "polling"


def create_health_app(state: RuntimeState) -> web.Application:
    app = web.Application()

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "version": APP_VERSION, "phase": state.phase})

    async def ready(_: web.Request) -> web.Response:
        payload = {
            "ready": state.ready,
            "version": APP_VERSION,
            "phase": state.phase,
            "database": state.database_ready,
            "telegram": state.telegram_ready,
            "bot_username": state.bot_username,
            "last_error": state.last_error,
        }
        return web.json_response(payload, status=200 if state.ready else 503)

    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    app.router.add_get("/ready", ready)
    return app


async def start_health_server(port: int, state: RuntimeState) -> web.AppRunner:
    runner = web.AppRunner(create_health_app(state), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    return runner
