import argparse
import logging
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, get_args

import httpx
import uvicorn

from tad_scraper import __version__
from tad_scraper.api import create_app
from tad_scraper.datasheet import parse_datasheet, subject_url
from tad_scraper.export import build_subject, write_outputs
from tad_scraper.http import Fetcher, FetchError
from tad_scraper.listing import (
    ListingKey,
    ListingPage,
    SubjectStub,
    is_individual_work,
    listing_url,
    merge_listings,
    parse_listing,
)
from tad_scraper.models import Datasheet, Lang, Meta, Program, Subject

logger = logging.getLogger(__name__)

_PROGRAMS: tuple[Program, ...] = get_args(Program)
_LANGS: tuple[Lang, ...] = get_args(Lang)
_PROGRESS_EVERY = 50
_DEFAULT_OUT_DIR = Path("data")

# (url, cache_key) -> HTML; a `parse` alparancsnál ez csak a gyorsítótárból olvas.
Source = Callable[[str, str], str]


class NotCachedError(Exception):
    pass


def _cache_only(cache_dir: Path) -> Source:
    def read(url: str, cache_key: str) -> str:
        path = cache_dir / cache_key
        if not path.is_file():
            raise NotCachedError(cache_key)
        with path.open(encoding="utf-8", newline="") as f:
            return f.read()

    return read


def _langs(value: str) -> tuple[Lang, ...]:
    wanted = {part.strip() for part in value.split(",") if part.strip()}
    if not wanted or wanted - set(_LANGS):
        raise argparse.ArgumentTypeError(f"a --lang értékei: hu, en (kapott: {value!r})")
    return tuple(lang for lang in _LANGS if lang in wanted)


def _rate(value: str) -> float:
    rate = float(value)
    if rate < 0:
        raise argparse.ArgumentTypeError(f"a --rate nem lehet negatív (kapott: {value!r})")
    return rate


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--include-inactive", action="store_true", help="az inaktív tárgyak is")
    common.add_argument(
        "--include-individual",
        action="store_true",
        help="az egyéni munkára épülő tárgyak is (önálló labor, diplomatervezés stb.)",
    )
    common.add_argument("--lang", type=_langs, default=_LANGS, help="nyelvek, vesszővel (hu,en)")
    common.add_argument("--no-persons", action="store_true", help="személynevek elhagyása")
    common.add_argument("--refresh", action="store_true", help="a gyorsítótár figyelmen kívül")
    common.add_argument("--limit", type=int, help="csak az első N tárgykód (rendezve)")
    common.add_argument("--rate", type=_rate, default=1.0, help="szünet a kérések közt (s)")
    common.add_argument("--cache-dir", type=Path, default=Path("cache"))
    common.add_argument("--out-dir", type=Path, default=_DEFAULT_OUT_DIR)
    common.add_argument(
        "--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"]
    )
    # A `serve` csak az adatmappát olvassa, ezért a scraper-kapcsolók nem tartoznak hozzá.
    serving = argparse.ArgumentParser(add_help=False)
    serving.add_argument("--host", default="127.0.0.1", help="figyelt cím")
    serving.add_argument("--port", type=int, default=8400, help="figyelt port")
    serving.add_argument(
        "--out-dir", type=Path, default=_DEFAULT_OUT_DIR, help="a subjects.json mappája"
    )
    parser = argparse.ArgumentParser(
        prog="tad-scraper", description="BME VIK tantárgyadatlap-scraper"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", parents=[common], help="listák letöltése, darabszámok kiírása")
    sub.add_parser("fetch", parents=[common], help="tárgyoldalak letöltése a gyorsítótárba")
    sub.add_parser("parse", parents=[common], help="kimenet a gyorsítótárból, hálózat nélkül")
    sub.add_parser("run", parents=[common], help="list + fetch + parse + írás")
    sub.add_parser("serve", parents=[serving], help="csak olvasható adat-API a kimeneti mappából")
    return parser


def _list_keys(include_inactive: bool) -> list[ListingKey]:
    actives: list[Literal[1, -1]] = [1, -1] if include_inactive else [1]
    programs: list[Program | Literal["all"]] = ["all", *_PROGRAMS]
    return [(program, active) for active in actives for program in programs]


def _load_listings(source: Source, keys: list[ListingKey]) -> dict[ListingKey, ListingPage]:
    pages: dict[ListingKey, ListingPage] = {}
    for program, active in keys:
        html = source(listing_url(program, active), f"list/{program}-{active}.html")
        page = parse_listing(html)
        if len(page.rows) != page.count:
            logger.warning(
                "%s active=%d: a lista %d sort ad, a számláló %d",
                program,
                active,
                len(page.rows),
                page.count,
            )
        pages[(program, active)] = page
    return pages


def _load_datasheet(
    source: Source, code: str, lang: Lang, errors: list[str]
) -> tuple[Datasheet | None, bool]:
    """(adatlap, sikerült-e a letöltés és az értelmezés)."""
    try:
        html = source(subject_url(code, lang), f"subjects/{code}.{lang}.html")
    except FetchError as exc:
        detail = "transport error" if exc.status is None else f"HTTP {exc.status}"
        errors.append(f"{lang}: {detail}")
        return None, False
    except NotCachedError:
        errors.append(f"{lang}: not cached")
        return None, False
    try:
        return parse_datasheet(html, lang), True
    except ValueError as exc:
        errors.append(f"parse: {lang}: {exc}")
        return None, False


def _fetched_at(cache_dir: Path, code: str) -> datetime | None:
    """A HU oldal gyorsítótár-fájljának ideje: ekkor jött le az adat a portálról."""
    path = cache_dir / f"subjects/{code}.hu.html"
    if not path.is_file():
        return None
    return datetime.fromtimestamp(int(path.stat().st_mtime), UTC)


def _process_subject(
    source: Source,
    stub: SubjectStub,
    langs: tuple[Lang, ...],
    *,
    no_persons: bool,
    cache_dir: Path,
) -> Subject:
    errors: list[str] = []
    sheets: dict[Lang, Datasheet | None] = {"hu": None, "en": None}
    for lang in langs:
        sheets[lang], ok = _load_datasheet(source, stub.row.code, lang, errors)
        # Ha a HU oldalon nincs adatlap, az EN oldalt sem kérjük le.
        if lang == "hu" and ok and sheets["hu"] is None:
            break
    return build_subject(
        stub,
        sheets["hu"],
        sheets["en"],
        fetch_error="; ".join(errors) or None,
        fetched_at=_fetched_at(cache_dir, stub.row.code),
        no_persons=no_persons,
    )


def _build_meta(
    args: argparse.Namespace,
    pages: dict[ListingKey, ListingPage],
    subjects: list[Subject],
    excluded_individual: list[str],
) -> Meta:
    def listed(active: Literal[1, -1]) -> int:
        page = pages.get(("all", active))
        return page.count if page is not None else 0

    per_program: dict[str, int] = {p: sum(p in s.programs for s in subjects) for p in _PROGRAMS}
    counts: dict[str, int] = {
        "listed_active": listed(1),
        "listed_inactive": listed(-1),
        "excluded_individual": len(excluded_individual),
        **per_program,
        "with_datasheet": sum(s.has_datasheet for s in subjects),
        "fetch_errors": sum(s.fetch_error is not None for s in subjects),
        "written": len(subjects),
    }
    return Meta(
        scraped_at=datetime.now(UTC),
        source=listing_url("all", 1),
        scraper_version=__version__,
        counts=counts,
        excluded_individual_codes=sorted(excluded_individual),
        options={
            "include_inactive": args.include_inactive,
            "include_individual": args.include_individual,
            "lang": list(args.lang),
            "no_persons": args.no_persons,
            "refresh": args.refresh,
            "limit": args.limit,
            "rate": args.rate,
        },
    )


def _process_all(
    source: Source, stubs: dict[str, SubjectStub], args: argparse.Namespace
) -> list[Subject]:
    codes = sorted(stubs)[: args.limit]
    subjects: list[Subject] = []
    for i, code in enumerate(codes, start=1):
        subjects.append(
            _process_subject(
                source,
                stubs[code],
                args.lang,
                no_persons=args.no_persons,
                cache_dir=args.cache_dir,
            )
        )
        if i % _PROGRESS_EVERY == 0 or i == len(codes):
            logger.info("%d/%d", i, len(codes))
    _log_error_summary(subjects)
    return subjects


def _log_error_summary(subjects: list[Subject]) -> None:
    failed = [s.code for s in subjects if s.fetch_error is not None]
    if failed:
        logger.warning("Tárgyankénti hiba: %d tárgy (%s)", len(failed), ", ".join(failed))
    else:
        logger.info("Tárgyankénti hiba: 0 tárgy")


def run(argv: list[str], transport: httpx.BaseTransport | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "serve":
        uvicorn.run(create_app(args.out_dir), host=args.host, port=args.port)
        return 0
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(name)s: %(message)s")
    keys = _list_keys(args.include_inactive)
    fetcher: Fetcher | None = None
    if args.command == "parse":
        source = _cache_only(args.cache_dir)
    else:
        fetcher = Fetcher(args.cache_dir, rate=args.rate, refresh=args.refresh, transport=transport)
        source = fetcher.get
    try:
        try:
            pages = _load_listings(source, keys)
        except (FetchError, NotCachedError, ValueError) as exc:
            logger.error("A lista nem tölthető be: %s", exc)
            return 1
        if args.command == "list":
            for (program, active), page in pages.items():
                print(f"{program} active={active}: {page.count}")
            return 0
        merged = merge_listings(pages)
        stubs = {
            code: stub
            for code, stub in merged.items()
            if args.include_individual or not is_individual_work(stub.row.name)
        }
        excluded = sorted(set(merged) - set(stubs))
        logger.info("Egyéni munkára épülő tárgy kihagyva: %d", len(excluded))
        subjects = _process_all(source, stubs, args)
        if args.command != "fetch":
            write_outputs(args.out_dir, subjects, _build_meta(args, pages, subjects, excluded))
        return 0
    finally:
        if fetcher is not None:
            fetcher.close()


def main(argv: list[str] | None = None) -> int:
    return run(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
