"""Markdown building blocks of the Hungarian block summaries.

The percentages and the no-value marker come from `evalkit.stats` (`percent`, `NO_VALUE`), so
every summary formats a rate the same way.
"""

from collections.abc import Sequence

from evalkit.stats import NO_VALUE, percent

# The Hungarian summary of a block, in its results directory.
SUMMARY_FILE = "summary.md"


def md_cell(value: object) -> str:
    """A table cell: a pipe is escaped and a line break becomes a space, so neither can end
    the cell or the row."""
    return str(value).replace("|", "\\|").replace("\r\n", " ").replace("\n", " ")


def md_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    """A markdown table; raises ValueError for a row whose width differs from the headers."""
    for row in rows:
        if len(row) != len(headers):
            raise ValueError(f"a row has {len(row)} cells, the table has {len(headers)} columns")
    lines = ["| " + " | ".join(md_cell(h) for h in headers) + " |",
             "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(md_cell(value) for value in row) + " |" for row in rows]
    return "\n".join(lines)


def fmt_rate(k: int, n: int) -> str:
    """`k / n (p%)` with the percentage of `evalkit.stats.percent`; NO_VALUE when n is 0."""
    return f"{k} / {n} ({percent(k, n)})" if n else NO_VALUE


def fmt_num(x: float, digits: int = 1) -> str:
    """A number with a decimal comma."""
    return f"{x:.{digits}f}".replace(".", ",")


def fmt_usd(x: float) -> str:
    """A cost in USD with four decimals and a decimal comma."""
    return f"{fmt_num(x, 4)} USD"
