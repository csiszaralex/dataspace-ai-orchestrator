import re

from bs4 import BeautifulSoup

_SOFT_HYPHEN = "\u00ad"
_WHITESPACE_RE = re.compile(r"\s+")


def make_soup(html: str) -> BeautifulSoup:
    """A gyorsítótár UTF-8 szövegéből soup, bájtként és rögzített kódolással.

    Str bemenetnél az lxml a lap `charset=iso-8859-2` metájára kb. 524 000 karakter után
    átértelmezi a szöveget, és a hosszú lapok vége mojibake lesz.
    """
    return BeautifulSoup(html.encode("utf-8"), "lxml", from_encoding="utf-8")


def collapse_space(text: str) -> str:
    """Lágy elválasztójel nélkül, minden szóközsorozat (U+00A0 is) egyetlen szóközzé."""
    return _WHITESPACE_RE.sub(" ", text.replace(_SOFT_HYPHEN, ""))


def normalize_space(text: str) -> str:
    """`collapse_space`, a két végén levágva."""
    return collapse_space(text).strip()
