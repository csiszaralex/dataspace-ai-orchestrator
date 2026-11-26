import json
import logging
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from tad_scraper.cli import run

FixtureReader = Callable[[str], str]

_ROW = (
    '<tr><td><a name="{code}" href="/kepzes/targyak/{code}/">{code}</a></td>'
    '<td>{name}</td><td><span title="Tanszék">MIT</span></td>'
    '<td style="text-align: right;">3 kredit</td></tr>'
)
_SUBJECT_PREFIX = "/kepzes/targyak/"


def _listing_html(codes: list[str], names: dict[str, str] | None = None) -> str:
    names = names or {}
    rows = "".join(_ROW.format(code=c, name=names.get(c, f"Tárgy {c}")) for c in codes)
    return (
        f"<html><body><p>Listázva: {len(codes)} tantárgy</p>"
        '<table class="subject_list"><tr class="header">'
        "<td>a</td><td>b</td><td>c</td><td>d</td></tr>"
        f"{rows}</table></body></html>"
    )


class Server:
    """MockTransport-kezelő: az active=1 listákra `listing`, az active=-1 listákra üres lista,
    a tárgyoldalakra a `pages`-ben megadott HTML, minden másra 404."""

    def __init__(self, listing: str, pages: dict[tuple[str, str], str] | None = None) -> None:
        self.listing = listing
        self.pages = pages or {}
        self.urls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.urls.append(str(request.url))
        path = request.url.path
        if path == _SUBJECT_PREFIX:
            active = request.url.params["active"]
            body = self.listing if active == "1" else _listing_html([])
            return httpx.Response(200, content=body.encode("iso-8859-2"))
        code, lang = path.removeprefix(_SUBJECT_PREFIX).strip("/").split("/")
        page = self.pages.get((code, lang))
        if page is None:
            return httpx.Response(404)
        return httpx.Response(200, content=page.encode("iso-8859-2"))

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def requested(self, fragment: str) -> list[str]:
        return [u for u in self.urls if fragment in u]


def _args(base: Path, *extra: str) -> list[str]:
    return [
        "--cache-dir",
        str(base / "cache"),
        "--out-dir",
        str(base / "out"),
        "--rate",
        "0",
        *extra,
    ]


def _read(base: Path, name: str) -> object:
    return json.loads((base / "out" / name).read_text(encoding="utf-8"))


def _seed_lists(base: Path, codes: list[str], names: dict[str, str] | None = None) -> None:
    lists = base / "cache" / "list"
    lists.mkdir(parents=True)
    for program in ("all", "bsc", "msc", "phd"):
        (lists / f"{program}-1.html").write_text(_listing_html(codes, names), encoding="utf-8")


def test_run_limit_writes_three_files_and_handles_404(
    tmp_path: Path, fixture_html: FixtureReader
) -> None:
    server = Server(fixture_html("list-all-1.html"))
    rc = run(["run", *_args(tmp_path, "--limit", "3")], transport=server.transport)
    assert rc == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    assert [s["code"] for s in subjects] == ["VIAUA000", "VIAUA001", "VIAUA002"]
    assert all(s["fetch_error"] for s in subjects)
    assert subjects[0]["fetch_error"] == "hu: HTTP 404; en: HTTP 404"
    meta = _read(tmp_path, "meta.json")
    assert isinstance(meta, dict)
    assert meta["counts"]["listed_active"] == 2109
    assert meta["counts"]["listed_inactive"] == 0
    assert meta["counts"]["written"] == 3
    assert meta["counts"]["fetch_errors"] == 3
    assert meta["options"]["limit"] == 3
    assert (tmp_path / "out" / "index.json").is_file()
    assert not server.requested("active=-1")
    assert len(server.requested("program=")) == 4


def test_parse_uses_cache_only(tmp_path: Path, fixture_html: FixtureReader) -> None:
    _seed_lists(tmp_path, ["VIMIAC04"])
    subjects_dir = tmp_path / "cache" / "subjects"
    subjects_dir.mkdir()
    for lang in ("hu", "en"):
        (subjects_dir / f"VIMIAC04.{lang}.html").write_text(
            fixture_html(f"VIMIAC04.{lang}.html"), encoding="utf-8"
        )

    def failing(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected request: {request.url}")

    rc = run(["parse", *_args(tmp_path)], transport=httpx.MockTransport(failing))
    assert rc == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    (subject,) = subjects
    assert subject["has_datasheet"] is True
    assert len(subject["hu"]["learning_outcomes"]) == 6
    assert subject["en"] is not None
    assert subject["fetch_error"] is None
    assert subject["fetched_at"] is not None  # a HU gyorsítótár-fájl ideje, parse módban is
    assert subject["programs"] == ["bsc", "msc", "phd"]


def test_parse_missing_subject_file_is_not_cached(tmp_path: Path) -> None:
    _seed_lists(tmp_path, ["VIMIAC04"])
    assert run(["parse", *_args(tmp_path)]) == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    assert subjects[0]["fetch_error"] == "hu: not cached; en: not cached"


def test_parse_missing_list_is_error(tmp_path: Path) -> None:
    assert run(["parse", *_args(tmp_path)]) == 1
    assert not (tmp_path / "out").exists()


def test_lang_hu_only_skips_en(tmp_path: Path, fixture_html: FixtureReader) -> None:
    server = Server(
        _listing_html(["VIMIAC04"]),
        {("VIMIAC04", "hu"): fixture_html("VIMIAC04.hu.html")},
    )
    assert run(["run", *_args(tmp_path, "--lang", "hu")], transport=server.transport) == 0
    assert not server.requested("/en/")
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    (subject,) = subjects
    assert subject["hu"] is not None
    assert subject["en"] is None
    assert subject["fetch_error"] is None
    assert subject["fetched_at"] is not None


def test_no_datasheet_skips_en_request(tmp_path: Path, fixture_html: FixtureReader) -> None:
    server = Server(
        _listing_html(["VIAUA043"]),
        {("VIAUA043", "hu"): fixture_html("VIAUA043.hu.html")},
    )
    assert run(["run", *_args(tmp_path)], transport=server.transport) == 0
    assert not server.requested("/en/")
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    (subject,) = subjects
    assert subject["has_datasheet"] is False
    assert subject["hu"] is None
    assert subject["en"] is None
    assert subject["fetch_error"] is None
    meta = _read(tmp_path, "meta.json")
    assert isinstance(meta, dict)
    assert meta["counts"]["with_datasheet"] == 0


def test_parse_error_is_recorded_not_raised(tmp_path: Path, fixture_html: FixtureReader) -> None:
    broken = '<html><body><div id="main"><fieldset>x</fieldset></div></body></html>'
    server = Server(
        _listing_html(["VIMIAC04"]),
        {("VIMIAC04", "hu"): fixture_html("VIMIAC04.hu.html"), ("VIMIAC04", "en"): broken},
    )
    assert run(["run", *_args(tmp_path)], transport=server.transport) == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    (subject,) = subjects
    assert subject["hu"] is not None
    assert subject["en"] is None
    assert subject["fetch_error"].startswith("parse: en: ")


def test_include_inactive_requests_second_all_list(
    tmp_path: Path, fixture_html: FixtureReader
) -> None:
    listing = fixture_html("list-all-1.html")
    plain = Server(listing)
    assert run(["list", *_args(tmp_path / "a")], transport=plain.transport) == 0
    assert not plain.requested("active=-1")

    server = Server(listing)
    rc = run(
        ["run", *_args(tmp_path / "b", "--include-inactive", "--limit", "1")],
        transport=server.transport,
    )
    assert rc == 0
    assert len(server.requested("active=-1")) == 4
    assert any("active=-1" in u and "program=all" in u for u in server.urls)
    meta = _read(tmp_path / "b", "meta.json")
    assert isinstance(meta, dict)
    assert meta["counts"]["listed_inactive"] == 0
    assert meta["options"]["include_inactive"] is True


def test_list_prints_counts(
    tmp_path: Path, fixture_html: FixtureReader, capsys: pytest.CaptureFixture[str]
) -> None:
    server = Server(fixture_html("list-all-1.html"))
    assert run(["list", *_args(tmp_path)], transport=server.transport) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "all active=1: 2109"
    assert len(out) == 4
    assert not (tmp_path / "out").exists()


def test_list_failure_exits_1_and_writes_nothing(tmp_path: Path) -> None:
    server = Server("<html>nincs szam</html>")
    assert run(["run", *_args(tmp_path)], transport=server.transport) == 1
    assert not (tmp_path / "out").exists()


def test_fetch_fills_cache_without_outputs(tmp_path: Path, fixture_html: FixtureReader) -> None:
    server = Server(
        _listing_html(["VIMIAC04"]),
        {
            ("VIMIAC04", "hu"): fixture_html("VIMIAC04.hu.html"),
            ("VIMIAC04", "en"): fixture_html("VIMIAC04.en.html"),
        },
    )
    assert run(["fetch", *_args(tmp_path)], transport=server.transport) == 0
    assert (tmp_path / "cache" / "subjects" / "VIMIAC04.hu.html").is_file()
    assert (tmp_path / "cache" / "subjects" / "VIMIAC04.en.html").is_file()
    assert not (tmp_path / "out").exists()


def _vimiac04_server(fixture_html: FixtureReader) -> Server:
    return Server(
        _listing_html(["VIMIAC04"]),
        {
            ("VIMIAC04", "hu"): fixture_html("VIMIAC04.hu.html"),
            ("VIMIAC04", "en"): fixture_html("VIMIAC04.en.html"),
        },
    )


def test_no_persons_empties_person_fields(tmp_path: Path, fixture_html: FixtureReader) -> None:
    server = _vimiac04_server(fixture_html)
    assert run(["run", *_args(tmp_path, "--no-persons")], transport=server.transport) == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    (subject,) = subjects
    for lang in ("hu", "en"):
        sheet = subject[lang]
        assert (sheet["responsible"], sheet["lecturers"], sheet["authors"]) == (None, [], [])
        assert sheet["objectives"]
    meta = _read(tmp_path, "meta.json")
    assert isinstance(meta, dict)
    assert meta["options"]["no_persons"] is True


def test_refresh_downloads_cached_pages_again(tmp_path: Path, fixture_html: FixtureReader) -> None:
    first = _vimiac04_server(fixture_html)
    assert run(["run", *_args(tmp_path)], transport=first.transport) == 0
    cached = _vimiac04_server(fixture_html)
    assert run(["run", *_args(tmp_path)], transport=cached.transport) == 0
    assert cached.urls == []
    refreshed = _vimiac04_server(fixture_html)
    assert run(["run", *_args(tmp_path, "--refresh")], transport=refreshed.transport) == 0
    assert len(refreshed.requested("program=")) == 4
    assert len(refreshed.requested("/VIMIAC04/")) == 2


def test_rerun_fetches_only_missing_pages_and_gives_same_output(
    tmp_path: Path, fixture_html: FixtureReader
) -> None:
    full = _vimiac04_server(fixture_html)
    assert run(["run", *_args(tmp_path)], transport=full.transport) == 0
    expected = (tmp_path / "out" / "subjects.json").read_bytes()
    (tmp_path / "cache" / "subjects" / "VIMIAC04.en.html").unlink()
    rerun = _vimiac04_server(fixture_html)
    assert run(["run", *_args(tmp_path)], transport=rerun.transport) == 0
    assert rerun.urls == ["https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/en/"]
    assert (tmp_path / "out" / "subjects.json").read_bytes() == expected


def test_summary_logs_subject_errors(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    server = Server(_listing_html(["VIMIAC04", "VIMIAC05"]))
    with caplog.at_level(logging.INFO):
        assert run(["fetch", *_args(tmp_path)], transport=server.transport) == 0
    (record,) = [r for r in caplog.records if "Tárgyankénti hiba" in r.getMessage()]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "Tárgyankénti hiba: 2 tárgy (VIMIAC04, VIMIAC05)"


def test_summary_logs_zero_errors_at_info(
    tmp_path: Path, fixture_html: FixtureReader, caplog: pytest.LogCaptureFixture
) -> None:
    server = _vimiac04_server(fixture_html)
    with caplog.at_level(logging.INFO):
        assert run(["run", *_args(tmp_path)], transport=server.transport) == 0
    (record,) = [r for r in caplog.records if "Tárgyankénti hiba" in r.getMessage()]
    assert record.levelno == logging.INFO
    assert record.getMessage() == "Tárgyankénti hiba: 0 tárgy"


def test_negative_rate_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        run(["parse", "--rate", "-1", "--cache-dir", str(tmp_path)])
    assert exc.value.code == 2


_INDIVIDUAL_NAMES = {"VIMIAL00": "Önálló laboratórium 1", "VIMIAT00": "Diplomatervezés 2"}


def test_individual_work_subjects_are_left_out_by_default(tmp_path: Path) -> None:
    _seed_lists(tmp_path, ["VIMIAC04", "VIMIAL00", "VIMIAT00"], _INDIVIDUAL_NAMES)
    assert run(["parse", *_args(tmp_path)]) == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    assert [s["code"] for s in subjects] == ["VIMIAC04"]
    index = _read(tmp_path, "index.json")
    assert isinstance(index, dict) and list(index) == ["VIMIAC04"]
    meta = _read(tmp_path, "meta.json")
    assert isinstance(meta, dict)
    assert meta["counts"]["listed_active"] == 3
    assert meta["counts"]["excluded_individual"] == 2
    assert meta["excluded_individual_codes"] == ["VIMIAL00", "VIMIAT00"]
    assert meta["counts"]["written"] == 1
    assert meta["options"]["include_individual"] is False


def test_include_individual_keeps_them(tmp_path: Path) -> None:
    _seed_lists(tmp_path, ["VIMIAC04", "VIMIAL00", "VIMIAT00"], _INDIVIDUAL_NAMES)
    assert run(["parse", *_args(tmp_path, "--include-individual")]) == 0
    subjects = _read(tmp_path, "subjects.json")
    assert isinstance(subjects, list)
    assert [s["code"] for s in subjects] == ["VIMIAC04", "VIMIAL00", "VIMIAT00"]
    meta = _read(tmp_path, "meta.json")
    assert isinstance(meta, dict)
    assert meta["counts"]["excluded_individual"] == 0
    assert meta["excluded_individual_codes"] == []
    assert meta["options"]["include_individual"] is True


def test_individual_work_pages_are_not_fetched(tmp_path: Path) -> None:
    listing = _listing_html(["VIMIAC04", "VIMIAL00"], _INDIVIDUAL_NAMES)
    server = Server(listing)
    assert run(["fetch", *_args(tmp_path)], transport=server.transport) == 0
    assert server.requested("/VIMIAC04/")
    assert not server.requested("/VIMIAL00/")


def test_serve_passes_its_options_to_uvicorn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, object] = {}
    monkeypatch.setattr("tad_scraper.cli.create_app", lambda data_dir: ("app", data_dir))
    monkeypatch.setattr(
        "tad_scraper.cli.uvicorn.run", lambda app, **kwargs: calls.update(app=app, **kwargs)
    )
    argv = ["serve", "--host", "0.0.0.0", "--port", "9000", "--out-dir", str(tmp_path)]
    assert run(argv) == 0
    assert calls == {"app": ("app", tmp_path), "host": "0.0.0.0", "port": 9000}


def test_serve_defaults_and_no_scraper_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}
    monkeypatch.setattr("tad_scraper.cli.create_app", lambda data_dir: data_dir)
    monkeypatch.setattr(
        "tad_scraper.cli.uvicorn.run", lambda app, **kwargs: calls.update(app=app, **kwargs)
    )
    assert run(["serve"]) == 0
    assert calls == {"app": Path("data"), "host": "127.0.0.1", "port": 8400}
    with pytest.raises(SystemExit):
        run(["serve", "--rate", "0"])
