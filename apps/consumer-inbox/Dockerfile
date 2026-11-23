FROM python:3.12-slim AS base
WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src

RUN uv sync --frozen --no-dev

ENV PORT=8500
EXPOSE 8500

CMD ["uv", "run", "uvicorn", "consumer_inbox.main:app", "--host", "0.0.0.0", "--port", "8500"]
