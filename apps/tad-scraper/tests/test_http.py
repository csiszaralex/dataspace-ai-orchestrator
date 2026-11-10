from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from tad_scraper.http import USER_AGENT, Fetcher, FetchError


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"ok")


def _make(
    tmp_path: Path,
    handler: Callable[[httpx.Request], httpx.Response] = _ok,
    **kwargs: object,
) -> Fetcher:
    kwargs.setdefault("sleep", lambda s: None)
    return Fetcher(tmp_path, transport=httpx.MockTransport(handler), **kwargs)  # type: ignore[arg-type]


def test_decodes_iso_8859_2(tmp_path: Path) -> None:
    body = "Épületvillamosság".encode("iso-8859-2")
    with _make(tmp_path, lambda r: httpx.Response(200, content=body)) as f:
        assert f.get("https://x/a", "subjects/A.hu.html") == "Épületvillamosság"
    cached = tmp_path / "subjects" / "A.hu.html"
    assert cached.read_text(encoding="utf-8") == "Épületvillamosság"
    assert not (tmp_path / "subjects" / "A.hu.html.part").exists()


def test_cache_hit_makes_no_request(tmp_path: Path) -> None:
    (tmp_path / "k.html").write_text("cached", encoding="utf-8")
    calls: list[httpx.Request] = []
    slept: list[float] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(200, content=b"x")

    with _make(tmp_path, handler, sleep=slept.append) as f:
        assert f.get("https://x/a", "k.html") == "cached"
    assert calls == []
    assert slept == []


def test_cache_preserves_line_endings(tmp_path: Path) -> None:
    body = b"a\r\nb\n"
    with _make(tmp_path, lambda r: httpx.Response(200, content=body)) as f:
        assert f.get("https://x/a", "k.html") == "a\r\nb\n"
        assert f.get("https://x/a", "k.html") == "a\r\nb\n"
    assert (tmp_path / "k.html").read_bytes() == body


def test_refresh_overrides_cache(tmp_path: Path) -> None:
    (tmp_path / "k.html").write_text("old", encoding="utf-8")
    calls: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(200, content=b"new")

    with _make(tmp_path, handler, refresh=True) as f:
        assert f.get("https://x/a", "k.html") == "new"
    assert len(calls) == 1
    assert (tmp_path / "k.html").read_text(encoding="utf-8") == "new"


def test_retries_on_503_then_succeeds(tmp_path: Path) -> None:
    responses = iter([503, 503, 200])
    slept: list[float] = []
    with _make(
        tmp_path,
        lambda r: httpx.Response(next(responses), content=b"ok"),
        sleep=slept.append,
    ) as f:
        assert f.get("https://x/a", "k.html") == "ok"
    assert slept == [1, 2]


def test_exhausted_retries_raise_fetch_error(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []
    slept: list[float] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(503)

    with _make(tmp_path, handler, sleep=slept.append) as f:
        with pytest.raises(FetchError) as e:
            f.get("https://x/a", "k.html")
    assert len(calls) == 4
    assert slept == [1, 2, 4]
    assert e.value.status == 503
    assert e.value.url == "https://x/a"
    assert not (tmp_path / "k.html").exists()


def test_transport_error_is_retried(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []
    slept: list[float] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        raise httpx.ConnectError("boom", request=r)

    with _make(tmp_path, handler, sleep=slept.append) as f:
        with pytest.raises(FetchError) as e:
            f.get("https://x/a", "k.html")
    assert len(calls) == 4
    assert slept == [1, 2, 4]
    assert e.value.status is None


def test_404_raises_without_retry(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []
    slept: list[float] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(404)

    with _make(tmp_path, handler, sleep=slept.append) as f:
        with pytest.raises(FetchError) as e:
            f.get("https://x/a", "k.html")
    assert e.value.status == 404
    assert len(calls) == 1
    assert slept == []


def test_rate_sleep_between_requests(tmp_path: Path) -> None:
    slept: list[float] = []
    with _make(tmp_path, rate=0.5, sleep=slept.append) as f:
        f.get("https://x/a", "a.html")
        f.get("https://x/b", "b.html")
    assert slept == [0.5]


def test_user_agent_header(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.headers["user-agent"])
        return httpx.Response(200, content=b"ok")

    with _make(tmp_path, handler) as f:
        f.get("https://x/a", "k.html")
    assert seen == [USER_AGENT]


def test_partial_write_is_not_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_replace(self: Path, target: object) -> Path:
        raise OSError("disk")

    monkeypatch.setattr(Path, "replace", failing_replace)
    with _make(tmp_path) as f:
        with pytest.raises(OSError, match="disk"):
            f.get("https://x/a", "k.html")
    assert not (tmp_path / "k.html").exists()
    assert not (tmp_path / "k.html.part").exists()
