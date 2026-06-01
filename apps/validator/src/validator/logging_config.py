"""Logging setup (orchestrator mintára)."""

import logging
import os
import sys

_configured = False


def setup_logging() -> None:
    """Konfigurálja a root loggert egy olvasható formátummal. Idempotens."""
    global _configured
    if _configured:
        return

    level = os.getenv("LOG_LEVEL", "INFO").upper()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
            datefmt="%H:%M:%S",
        )
    )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # Az httpx INFO logjai zajosak — feljebb állítjuk
    logging.getLogger("httpx").setLevel(logging.WARNING)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def truncate(value: object, limit: int = 500) -> str:
    """Hosszú értékeket levág a logoláshoz."""
    text = value if isinstance(value, str) else repr(value)
    if len(text) > limit:
        return text[:limit] + f"… (+{len(text) - limit} char)"
    return text
