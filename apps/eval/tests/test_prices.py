import pytest

from evalkit.prices import PRICES_FILE, cost_usd, load_prices


def test_prices_file_lives_in_the_app_directory() -> None:
    assert PRICES_FILE.name == "prices.json"
    assert PRICES_FILE.is_file()


def test_input_and_output_tokens_of_fable() -> None:
    prices = load_prices()
    cost = cost_usd(prices, "claude-fable-5-2", input_tokens=1_000_000, output_tokens=1_000_000)
    assert cost == pytest.approx(48.0)


def test_batch_halves_the_whole_cost() -> None:
    prices = load_prices()
    cost = cost_usd(
        prices, "claude-fable-5-2", input_tokens=1_000_000, output_tokens=1_000_000, batch=True
    )
    assert cost == pytest.approx(24.0)


def test_cache_read_and_cache_write_of_opus() -> None:
    prices = load_prices()
    read = cost_usd(
        prices, "claude-opus-5-5", input_tokens=0, output_tokens=0, cache_read=1_000_000
    )
    write = cost_usd(
        prices, "claude-opus-5-5", input_tokens=0, output_tokens=0, cache_write=1_000_000
    )
    assert read == pytest.approx(0.2)
    assert write == pytest.approx(5.0)


def test_cache_read_price_is_per_model() -> None:
    prices = load_prices()
    costs = {
        model: cost_usd(prices, model, input_tokens=0, output_tokens=0, cache_read=1_000_000)
        for model in ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5")
    }
    assert costs == pytest.approx(
        {"claude-fable-5-2": 0.2, "claude-opus-5-5": 0.2, "claude-sonnet-5-5": 0.1}
    )


def test_unknown_model_raises_key_error() -> None:
    prices = load_prices()
    with pytest.raises(KeyError):
        cost_usd(prices, "claude-unknown-1", input_tokens=1, output_tokens=1)


def test_dated_snapshot_resolves_to_its_model() -> None:
    prices = load_prices()
    dated = cost_usd(prices, "claude-opus-5-5-20261101", input_tokens=1_000_000, output_tokens=0)
    assert dated == pytest.approx(4.0)


def test_a_prefix_of_a_known_id_does_not_resolve() -> None:
    prices = load_prices()
    with pytest.raises(KeyError):
        cost_usd(prices, "claude-opus-5", input_tokens=1, output_tokens=1)
