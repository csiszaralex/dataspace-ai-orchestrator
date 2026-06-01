"""FastAPI HTTP entry point for the semantic validator."""

import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .aggregator import Aggregator
from .logging_config import get_logger, setup_logging
from .models import ValidationRequest, ValidationResult
from .ontology_loader import OntologyLoader

load_dotenv()
setup_logging()

log = get_logger("validator.api")

AI_ENABLED = os.getenv("VALIDATOR_AI_ENABLED", "false").lower() == "true"

app = FastAPI(title="thesis-validator", version="0.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_loader = OntologyLoader()
_aggregator = Aggregator(loader=_loader, ai_enabled=AI_ENABLED)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/profiles")
async def profiles() -> dict[str, list[str]]:
    return {"profiles": _loader.profiles()}


@app.post("/validate", response_model=ValidationResult)
async def validate(req: ValidationRequest) -> ValidationResult:
    log.info("validate: profile=%s resource_id=%s", req.domain_profile, req.resource_id)
    result = _aggregator.validate(
        data_resource=req.data_resource,
        profile=req.domain_profile,
        resource_id=req.resource_id,
    )
    log.info("validate: status=%s violations=%d", result.overall_status.value,
             len(result.shacl_violations))
    return result
