FROM python:3.12-slim AS base
WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY seed ./seed

RUN uv sync --frozen --no-dev

ENV PORT=8200
EXPOSE 8200

CMD ["uv", "run", "uvicorn", "catalog_stub.main:app", "--host", "0.0.0.0", "--port", "8200"]
