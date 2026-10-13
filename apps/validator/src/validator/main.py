"""FastAPI HTTP entry point for the semantic validator."""

import os

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .aggregator import Aggregator
from .layers.ai_assessment import AiLayer
from .layers.shacl_validation import ShapesError
from .logging_config import get_logger, setup_logging
from .models import (
    MultiValidationRequest,
    MultiValidationResult,
    ValidationRequest,
    ValidationResult,
)
from .multi import validate_multi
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
_aggregator = Aggregator(loader=_loader, ai=AiLayer() if AI_ENABLED else None)


@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "ai_enabled": AI_ENABLED}


@app.get("/profiles")
async def profiles() -> dict[str, list[str]]:
    return {"profiles": _loader.profiles()}


@app.post("/validate", response_model=ValidationResult)
async def validate(req: ValidationRequest) -> ValidationResult:
    log.info("validate: profile=%s resource_id=%s", req.domain_profile, req.resource_id)
    result = await _aggregator.validate(
        data_resource=req.data_resource,
        profile=req.domain_profile,
        resource_id=req.resource_id,
    )
    log.info("validate: status=%s violations=%d", result.overall_status.value,
             len(result.shacl_violations))
    return result


# NOTE: POST /validate/{resource_id} must be registered AFTER /validate/multi.
@app.post("/validate/multi", response_model=MultiValidationResult)
async def validate_multi_endpoint(req: MultiValidationRequest) -> MultiValidationResult:
    if req.profiles != "all" and not req.profiles:
        raise HTTPException(status_code=422, detail="profiles must not be empty")
    log.info("validate/multi: profiles=%s mode=%s", req.profiles, req.mode)
    return await validate_multi(_aggregator, _loader, req.data_resource, req.profiles,
                                req.mode, req.resource_id)


@app.exception_handler(ShapesError)
async def _shapes_error(_: Request, exc: ShapesError) -> JSONResponse:
    log.error("shapes error: %s", exc)
    return JSONResponse(status_code=500, content={"error": "shapes-error", "message": str(exc)})
