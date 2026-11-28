"""Model prices (from prices.json) and the cost of one model call."""

from pathlib import Path

from pydantic import BaseModel

from evalkit import APP_DIR

PRICES_FILE = APP_DIR / "prices.json"

_PER_MILLION = 1_000_000


class ModelPrice(BaseModel):
    input_usd_per_mtok: float  # uncached input tokens
    output_usd_per_mtok: float
    cache_read_usd_per_mtok: float  # input tokens served from the prompt cache


class Prices(BaseModel):
    as_of: str
    source: str
    models: dict[str, ModelPrice]
    cache_write_multiplier: float  # of the input price
    batch_multiplier: float  # of the whole cost of a batch call

    def resolve(self, model: str) -> str:
        """The priced id of `model`; a dated snapshot (`<known id>-<suffix>`) resolves to
        its id. Raises KeyError for an unknown model."""
        if model in self.models:
            return model
        for known in self.models:
            if model.startswith(known + "-"):
                return known
        raise KeyError(f"no price for model {model!r}")


def load_prices(path: Path = PRICES_FILE) -> Prices:
    return Prices.model_validate_json(path.read_text(encoding="utf-8"))


def cost_usd(
    prices: Prices,
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
    batch: bool = False,
) -> float:
    """USD cost of one call. The token counts follow the API's usage fields: `input_tokens`
    excludes the cache-read and cache-write tokens, so the four parts add up. Raises
    KeyError for a model without a price."""
    return _cost(
        prices, prices.models[prices.resolve(model)], input_tokens=input_tokens,
        output_tokens=output_tokens, cache_read=cache_read, cache_write=cache_write, batch=batch,
    )


def dearest_rates_cost_usd(
    prices: Prices,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
    batch: bool = False,
) -> float:
    """Upper-bound cost of a call by a model without a price: each rate is the maximum
    of that rate over the models of prices.json."""
    dearest = ModelPrice(
        input_usd_per_mtok=max(p.input_usd_per_mtok for p in prices.models.values()),
        output_usd_per_mtok=max(p.output_usd_per_mtok for p in prices.models.values()),
        cache_read_usd_per_mtok=max(p.cache_read_usd_per_mtok for p in prices.models.values()),
    )
    return _cost(
        prices, dearest, input_tokens=input_tokens, output_tokens=output_tokens,
        cache_read=cache_read, cache_write=cache_write, batch=batch,
    )


def call_cost_usd(
    prices: Prices,
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
    batch: bool = False,
) -> tuple[float, bool]:
    """(cost, estimated) of one call: `cost_usd` for a model with a price, else the dearest
    rates of prices.json (`dearest_rates_cost_usd`), marked estimated. Never raises for an
    unknown model."""
    try:
        prices.resolve(model)
    except KeyError:
        return dearest_rates_cost_usd(
            prices, input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read=cache_read, cache_write=cache_write, batch=batch,
        ), True
    return cost_usd(
        prices, model, input_tokens=input_tokens, output_tokens=output_tokens,
        cache_read=cache_read, cache_write=cache_write, batch=batch,
    ), False


def _cost(
    prices: Prices,
    price: ModelPrice,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read: int,
    cache_write: int,
    batch: bool,
) -> float:
    per_input = price.input_usd_per_mtok
    cost = (
        input_tokens * per_input
        + output_tokens * price.output_usd_per_mtok
        + cache_read * price.cache_read_usd_per_mtok
        + cache_write * per_input * prices.cache_write_multiplier
    ) / _PER_MILLION
    if batch:
        cost *= prices.batch_multiplier
    return cost
