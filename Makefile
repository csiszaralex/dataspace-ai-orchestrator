.PHONY: help install install-val dev dev-val dev-stub tad-run down build lint lint-val test test-val verify-shapes clean

help:
	@echo "Targets:"
	@echo "  install     - Telepíti a TS és Python függőségeket (orchestrator + validator + catalog-stub + tad-scraper + consumer-inbox)"
	@echo "  install-val - Csak a validator Python függőségeit telepíti"
	@echo "  dev         - Indítja az egész stack-et docker-compose-zal"
	@echo "  dev-val     - Validator service indítása lokálisan (uvicorn, 8100)"
	@echo "  dev-stub    - catalog-stub indítása lokálisan (uvicorn, 8200)"
	@echo "  tad-run     - tad-scraper teljes futtatása (a portal.vik.bme.hu-ra kér, udvariasan)"
	@echo "  down        - Megállítja a stack-et"
	@echo "  build       - Buildeli az összes app-ot"
	@echo "  lint        - Lintel mindent (TS + Python + validator + catalog-stub + tad-scraper + consumer-inbox)"
	@echo "  lint-val    - Csak a validator lintelése"
	@echo "  test        - Tesztek futtatása (TS + Python + validator + catalog-stub + tad-scraper + consumer-inbox)"
	@echo "  test-val    - Csak a validator tesztek futtatása"
	@echo "  verify-shapes - Validator SHACL shapes + ontológia ellenőrzése (CLI)"
	@echo "  clean       - Build artifaktok törlése"

install:
	pnpm install
	cd apps/orchestrator && uv sync
	cd apps/validator && uv sync
	cd apps/catalog-stub && uv sync
	cd apps/tad-scraper && uv sync
	cd apps/consumer-inbox && uv sync

dev:
	docker compose up --build

down:
	docker compose down

build:
	pnpm -r build
	cd apps/orchestrator && uv build

lint:
	pnpm -r lint
	cd apps/orchestrator && uv run ruff check .
	cd apps/validator && uv run ruff check .
	cd apps/catalog-stub && uv run ruff check .
	cd apps/tad-scraper && uv run ruff check .
	cd apps/consumer-inbox && uv run ruff check .

test:
	pnpm -r test
	cd apps/orchestrator && uv run pytest
	cd apps/validator && uv run pytest -v
	cd apps/catalog-stub && uv run pytest -q
	cd apps/tad-scraper && uv run pytest -q
	cd apps/consumer-inbox && uv run pytest -q

install-val:
	cd apps/validator && uv sync

dev-val:
	cd apps/validator && uv run uvicorn validator.main:app --reload --port 8100

dev-stub:
	cd apps/catalog-stub && uv run uvicorn catalog_stub.main:app --reload --port 8200

test-val:
	cd apps/validator && uv run pytest -v

lint-val:
	cd apps/validator && uv run ruff check .

verify-shapes:
	cd apps/validator && uv run verify-shapes

tad-run:
	cd apps/tad-scraper && uv run tad-scraper run

clean:
	pnpm -r exec rm -rf dist .next node_modules/.cache
	cd apps/orchestrator && rm -rf dist .pytest_cache .ruff_cache __pycache__
