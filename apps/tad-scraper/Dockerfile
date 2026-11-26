FROM python:3.12-slim AS base
WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY data ./data

RUN uv sync --frozen --no-dev

EXPOSE 8400

CMD ["uv", "run", "tad-scraper", "serve", "--host", "0.0.0.0", "--port", "8400"]
