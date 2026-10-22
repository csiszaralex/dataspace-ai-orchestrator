"""FastAPI HTTP entry point for the semantic validator."""

from datetime import UTC, datetime

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .aggregator import Aggregator
from .catalog_client import CatalogClient, CatalogError, env_flag, extract_sample, quality_score
from .feedback import no_sample_feedback
from .layers.ai_assessment import AiLayer
from .layers.shacl_validation import ShapesError
from .logging_config import get_logger, setup_logging
from .models import (
    MultiValidationRequest,
    MultiValidationResult,
    OfferingValidationResult,
    OverallStatus,
    ValidationRequest,
    ValidationResult,
)
from .multi import validate_multi
from .offering import build_quality_declaration, validate_offering_document
from .ontology_loader import OntologyLoader

load_dotenv()
setup_logging()

log = get_logger("validator.api")

AI_ENABLED = env_flag("VALIDATOR_AI_ENABLED", False)

app = FastAPI(title="thesis-validator", version="0.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_loader = OntologyLoader()
_aggregator = Aggregator(loader=_loader, ai=AiLayer() if AI_ENABLED else None)
_catalog = CatalogClient()


@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "ai_enabled": AI_ENABLED}


@app.get("/profiles")
async def profiles() -> dict[str, object]:
    return {"profiles": _loader.profiles(),
            "kinds": {name: _loader.entry(name).kind for name in _loader.profiles()}}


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


# NOTE: POST /validate/{resource_id} must be registered AFTER /validate/multi and
# /validate/offering/{offering_id}.
@app.post("/validate/multi", response_model=MultiValidationResult)
async def validate_multi_endpoint(req: MultiValidationRequest) -> MultiValidationResult:
    if req.profiles != "all" and not req.profiles:
        raise HTTPException(status_code=422, detail="profiles must not be empty")
    log.info("validate/multi: profiles=%s mode=%s", req.profiles, req.mode)
    return await validate_multi(_aggregator, _loader, req.data_resource, req.profiles,
                                req.mode, req.resource_id)


@app.post("/validate/offering/{offering_id}", response_model=OfferingValidationResult)
async def validate_offering(offering_id: str) -> OfferingValidationResult:
    offering = await _catalog.get_offering(offering_id)
    result = await validate_offering_document(_aggregator, offering, offering_id)
    log.info("validate/offering/%s: entry=%s policies=%s overall=%s", offering_id,
             result.entry.overall_status.value,
             [p.overall_status.value for p in result.policies], result.overall_status.value)
    return result


@app.exception_handler(ShapesError)
async def _shapes_error(_: Request, exc: ShapesError) -> JSONResponse:
    log.error("shapes error: %s", exc)
    return JSONResponse(status_code=500, content={"error": "shapes-error", "message": str(exc)})


@app.exception_handler(CatalogError)
async def _catalog_error(_: Request, exc: CatalogError) -> JSONResponse:
    if exc.status == 404:
        return JSONResponse(status_code=404,
                            content={"error": "resource-not-found", "message": str(exc)})
    log.warning("catalog error: %s", exc)
    return JSONResponse(status_code=502,
                        content={"error": "catalog-unavailable", "message": str(exc)})


@app.post("/validate/{resource_id}", response_model=ValidationResult)
async def validate_by_id(resource_id: str, profile: str | None = None) -> ValidationResult:
    if profile is not None and profile not in _loader.profiles():
        raise HTTPException(status_code=422, detail=f"unknown profile: {profile}")
    resource = await _catalog.get_resource(resource_id)
    sample = extract_sample(resource)
    if sample is None:
        log.info("validate/%s: no sample", resource_id)
        return ValidationResult(
            resource_id=resource_id, domain_profile=profile or "auto",
            structurally_valid=False, shacl_conforms=False, shacl_violations=[],
            ai_assessment=None, overall_status=OverallStatus.NO_SAMPLE,
            feedback=no_sample_feedback(resource_id), payload_source="none",
        )
    if profile is not None:
        result = await _aggregator.validate(sample, profile, resource_id)
    else:
        multi = await validate_multi(_aggregator, _loader, sample, _loader.profiles(kind="record"),
                                     "best-match", resource_id)
        assert multi.best_match is not None   # the record profile list is never empty
        result = multi.best_match
    result.payload_source = "anonymized_extract"
    result.quality_score = quality_score(result.overall_status)
    if result.quality_score is not None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        declaration = build_quality_declaration(result, stamp, score=result.quality_score)
        try:
            result.catalog_updated = await _catalog.patch_quality(
                resource_id, result.quality_score, stamp, declaration.model_dump(by_alias=True)
            )
        except CatalogError as exc:
            log.warning("validate/%s: qualityScore write-back failed: %s", resource_id, exc)
            result.catalog_updated = False
    log.info("validate/%s: profile=%s status=%s quality=%s updated=%s", resource_id,
             result.domain_profile, result.overall_status.value, result.quality_score,
             result.catalog_updated)
    return result
