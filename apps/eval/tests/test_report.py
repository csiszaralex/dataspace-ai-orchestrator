from evalkit.report import fmt_rate, fmt_usd, md_table
from evalkit.stats import NO_VALUE


def test_fmt_rate_without_a_denominator_is_no_value() -> None:
    assert fmt_rate(0, 0) == NO_VALUE


def test_fmt_rate_shows_the_counts_and_the_percentage() -> None:
    assert fmt_rate(7, 12) == "7 / 12 (58,3%)"
    assert fmt_rate(0, 4) == "0 / 4 (0,0%)"


def test_fmt_usd_uses_a_decimal_comma() -> None:
    assert fmt_usd(0.65) == "0,6500 USD"
    assert fmt_usd(12.0) == "12,0000 USD"


def test_md_table_escapes_a_pipe_and_a_newline_in_a_cell() -> None:
    table = md_table(["a", "b|c"], [["x|y", "line\nbreak"], [1, None]])
    assert table.splitlines() == [
        "| a | b\\|c |",
        "|---|---|",
        "| x\\|y | line break |",
        "| 1 | None |",
    ]


def test_md_table_refuses_a_row_of_another_width() -> None:
    try:
        md_table(["a", "b"], [["only one"]])
    except ValueError as exc:
        assert "2" in str(exc)
    else:
        raise AssertionError("a short row was accepted")
