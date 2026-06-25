from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

APP_VERSION = "6.1.0"


def _clean(value: str | None) -> str:
    return (value or "").strip().strip('"').strip("'")


def _truthy(value: str | None) -> bool:
    return _clean(value).lower() in {"1", "true", "yes", "on"}


def normalize_database_url(value: str) -> str:
    value = _clean(value)
    if value.startswith("postgres://"):
        return "postgresql+asyncpg://" + value.removeprefix("postgres://")
    if value.startswith("postgresql://"):
        return "postgresql+asyncpg://" + value.removeprefix("postgresql://")
    if value.startswith("sqlite:///") and not value.startswith("sqlite+aiosqlite:///"):
        return "sqlite+aiosqlite:///" + value.removeprefix("sqlite:///")
    return value


def _parse_admin_ids(raw: str) -> frozenset[int]:
    try:
        ids = frozenset(int(part.strip()) for part in raw.split(",") if part.strip())
    except ValueError as exc:
        raise RuntimeError("ADMIN_IDS must contain only numeric Telegram IDs separated by commas") from exc
    if not ids:
        raise RuntimeError("ADMIN_IDS is empty")
    return ids


def _positive_int(name: str, default: int) -> int:
    raw = _clean(os.getenv(name)) or str(default)
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if value <= 0:
        raise RuntimeError(f"{name} must be greater than zero")
    return value


def _postgres_url_from_parts() -> str | None:
    """Build a PostgreSQL URL when Railway variables were referenced separately."""

    host = _clean(os.getenv("PGHOST") or os.getenv("POSTGRES_HOST"))
    user = _clean(os.getenv("PGUSER") or os.getenv("POSTGRES_USER"))
    password = _clean(os.getenv("PGPASSWORD") or os.getenv("POSTGRES_PASSWORD"))
    database = _clean(os.getenv("PGDATABASE") or os.getenv("POSTGRES_DB"))
    port = _clean(os.getenv("PGPORT") or os.getenv("POSTGRES_PORT")) or "5432"

    if not all((host, user, password, database)):
        return None

    return (
        "postgresql+asyncpg://"
        f"{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(database, safe='')}"
    )


def _sqlite_fallback(environment: str) -> tuple[str, str, bool]:
    """Return a writable SQLite URL so a missing DATABASE_URL cannot crash startup.

    A Railway volume is persistent. /app/data is only a safety fallback and can be
    replaced during a redeploy, so PostgreSQL is still the recommended production DB.
    """

    explicit_path = _clean(os.getenv("SQLITE_PATH"))
    volume_path = _clean(os.getenv("RAILWAY_VOLUME_MOUNT_PATH"))

    if explicit_path:
        path = Path(explicit_path).expanduser()
        source = "SQLITE_PATH"
        persistent = True
    elif volume_path:
        path = Path(volume_path) / "vpn_shop.db"
        source = "RAILWAY_VOLUME_MOUNT_PATH"
        persistent = True
    elif environment == "local":
        path = Path("./vpn_shop.db")
        source = "local-default"
        persistent = True
    else:
        path = Path("/app/data/vpn_shop.db")
        source = "railway-safety-fallback"
        persistent = False

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = Path("/tmp/vpn_shop.db")
        source = "temporary-safety-fallback"
        persistent = False
        path.parent.mkdir(parents=True, exist_ok=True)

    absolute = path.resolve()
    return f"sqlite+aiosqlite:///{absolute}", source, persistent


def resolve_database(environment: str) -> tuple[str, str, bool]:
    """Resolve DB configuration in a Railway-friendly order.

    1. DATABASE_URL (normal Railway reference variable)
    2. DATABASE_PRIVATE_URL / DATABASE_PUBLIC_URL
    3. PGHOST/PGUSER/... variables
    4. Writable SQLite safety fallback unless REQUIRE_POSTGRES=true
    """

    unresolved_reference_seen = False
    for name in ("DATABASE_URL", "DATABASE_PRIVATE_URL", "DATABASE_PUBLIC_URL"):
        value = _clean(os.getenv(name))
        if not value:
            continue
        if "${{" in value:
            unresolved_reference_seen = True
            continue
        normalized = normalize_database_url(value)
        is_persistent = normalized.startswith("postgresql+asyncpg://") or environment == "local"
        return normalized, name, is_persistent

    from_parts = _postgres_url_from_parts()
    if from_parts:
        return from_parts, "PG* variables", True

    if _truthy(os.getenv("REQUIRE_POSTGRES")):
        detail = " The Railway reference was pasted as unresolved text." if unresolved_reference_seen else ""
        raise RuntimeError(
            "PostgreSQL is required but no usable database variables were found. "
            "Add DATABASE_URL as a Railway reference variable." + detail
        )

    return _sqlite_fallback(environment)


@dataclass(frozen=True, slots=True)
class Config:
    bot_token: str
    admin_ids: frozenset[int]
    database_url: str
    database_source: str
    database_persistent: bool
    store_name: str
    support_username: str
    port: int
    environment: str
    startup_retries: int
    startup_retry_delay: int

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        token = _clean(os.getenv("BOT_TOKEN"))
        admins = _clean(os.getenv("ADMIN_IDS"))
        environment = _clean(os.getenv("RAILWAY_ENVIRONMENT_NAME")) or "local"

        if not token:
            raise RuntimeError("BOT_TOKEN is missing")
        if ":" not in token or " " in token:
            raise RuntimeError("BOT_TOKEN format is invalid")
        if not admins:
            raise RuntimeError("ADMIN_IDS is missing")

        database_url, database_source, database_persistent = resolve_database(environment)

        return cls(
            bot_token=token,
            admin_ids=_parse_admin_ids(admins),
            database_url=database_url,
            database_source=database_source,
            database_persistent=database_persistent,
            store_name=_clean(os.getenv("STORE_NAME")) or "NOVA VPN",
            support_username=_clean(os.getenv("SUPPORT_USERNAME")).lstrip("@"),
            port=_positive_int("PORT", 8080),
            environment=environment,
            startup_retries=_positive_int("STARTUP_RETRIES", 12),
            startup_retry_delay=_positive_int("STARTUP_RETRY_DELAY", 5),
        )
