"""Evaluation harness of the thesis: measurement blocks, cost ledger and run store."""

from pathlib import Path

# The app directory (apps/eval). Resolved from the source tree, so it holds for the
# editable install that `uv sync` makes; prices.json and results/ live here.
APP_DIR = Path(__file__).resolve().parents[2]
