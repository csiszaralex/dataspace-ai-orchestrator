import logging
import time
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Self

import httpx

logger = logging.getLogger(__name__)

USER_AGENT = "dataspace-ai-orchestrator tad-scraper (BME VIK diplomamunka)"

_ENCODING = "iso-8859-2"
_FIRST_BACKOFF = 1.0


class FetchError(Exception):
    def __init__(self, url: str, status: int | None) -> None:
        self.url = url
        self.status = status
        detail = "transport error" if status is None else f"HTTP {status}"
        super().__init__(f"fetch failed for {url}: {detail}")


class Fetcher:
    """Udvarias letöltő: lemezes gyorsítótár, kérések közti szünet, újrapróbálás."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        rate: float = 1.0,
        retries: int = 3,
        refresh: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cache_dir = cache_dir
        self._rate = rate
        self._retries = retries
        self._refresh = refresh
        self._sleep = sleep
        self._requested = False
        self._client = httpx.Client(
            transport=transport,
            headers={"User-Agent": USER_AGENT},
            timeout=30.0,
            follow_redirects=True,
        )

    def get(self, url: str, cache_key: str) -> str:
        path = self._cache_dir / cache_key
        if not self._refresh and path.is_file():
            with path.open(encoding="utf-8", newline="") as f:
                return f.read()
        text = self._download(url)
        self._write_cache(path, text)
        return text

    def _download(self, url: str) -> str:
        # Rate-szünet csak a Fetcher korábbi hálózati kérése után; az újrapróbálások
        # között kizárólag a backoff vár.
        if self._requested:
            self._sleep(self._rate)
        self._requested = True
        backoff = _FIRST_BACKOFF
        status: int | None = None
        for attempt in range(self._retries + 1):
            if attempt:
                self._sleep(backoff)
                backoff *= 2
            try:
                response = self._client.get(url)
            except httpx.TransportError as exc:
                logger.warning("transport error for %s: %s", url, exc)
                status = None
                continue
            status = response.status_code
            if response.is_success:
                return response.content.decode(_ENCODING)
            if status < 500:
                raise FetchError(url, status)
            logger.warning("HTTP %d for %s", status, url)
        raise FetchError(url, status)

    @staticmethod
    def _write_cache(path: Path, text: str) -> None:
        part = path.with_name(path.name + ".part")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with part.open("w", encoding="utf-8", newline="") as f:
                f.write(text)
            part.replace(path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
