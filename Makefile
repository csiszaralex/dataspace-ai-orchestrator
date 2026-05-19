.PHONY: help install dev down build lint test clean

help:
	@echo "Targets:"
	@echo "  install  - Telepíti a TS és Python függőségeket"
	@echo "  dev      - Indítja az egész stack-et docker-compose-zal"
	@echo "  down     - Megállítja a stack-et"
	@echo "  build    - Buildeli az összes app-ot"
	@echo "  lint     - Lintel mindent (TS + Python)"
	@echo "  test     - Tesztek futtatása"
	@echo "  clean    - Build artifaktok törlése"

install:
	pnpm install
	cd apps/orchestrator && uv sync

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

test:
	pnpm -r test
	cd apps/orchestrator && uv run pytest

clean:
	pnpm -r exec rm -rf dist .next node_modules/.cache
	cd apps/orchestrator && rm -rf dist .pytest_cache .ruff_cache __pycache__
