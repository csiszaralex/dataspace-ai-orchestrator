"""FastAPI HTTP entry point for the semantic validator."""

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .logging_config import get_logger, setup_logging

load_dotenv()
setup_logging()

log = get_logger("validator.api")

app = FastAPI(title="thesis-validator", version="0.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
