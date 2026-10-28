"""FastAPI HTTP entry point for the orchestrator.

POST /chat              4-stage pipeline -> PipelineResponse
                        (502 with partial trace on error)
POST /chat/single-shot  the original agentic loop (agent.py) -> {reply}
POST /jobs              asynchronous pipeline run (202 {job_id, status}); mode 4stage|single-shot
GET  /jobs/{id}         JobView with the live StageTrace (404 if unknown)
POST /jobs/{id}/execute human-approved steps ({approved_steps}) -> JobView
                        (403 without flag, 404, 409, 502 with JobView)
GET  /health            {status, execute_allowed, mandate}
"""

import asyncio
import os
from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .agent import run_agent
from .jobs import JobStore, run_job
from .llm import LlmClient
from .logging_config import get_logger, setup_logging
from .mandate import load_mandate
from .mcp_client import HttpMcpTools
from .models import JobView, PipelineResponse
from .pipeline import PipelineError, execute_proposal, run_pipeline

load_dotenv()
setup_logging()

log = get_logger("orchestrator.api")

MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:4000/mcp")
EXECUTE_ALLOWED = os.getenv("PIPELINE_EXECUTE_ALLOWED", "false").strip().lower() in (
    "1", "true", "yes", "on",
)

app = FastAPI(title="thesis-orchestrator", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@lru_cache(maxsize=1)
def get_llm() -> LlmClient:
    return LlmClient()


@lru_cache(maxsize=1)
def get_mcp() -> HttpMcpTools:
    return HttpMcpTools(MCP_SERVER_URL)


class ChatRequest(BaseModel):
    message: str
    execute: bool = False


class SingleShotRequest(BaseModel):
    message: str


class ChatReply(BaseModel):
    reply: str


@app.get("/health")
async def health() -> dict[str, object]:
    try:
        m = load_mandate()
        mandate = {k: m.get(k) for k in ("mandateId", "version", "status",
                                         "requiresHumanApproval", "maxWritesPerRun")}
    except (OSError, ValueError) as exc:
        mandate = {"error": str(exc)}
    return {"status": "ok", "execute_allowed": EXECUTE_ALLOWED, "mandate": mandate}


@app.post("/chat", response_model=PipelineResponse, responses={502: {"model": PipelineResponse}})
async def chat(req: ChatRequest) -> JSONResponse:
    if req.execute and not EXECUTE_ALLOWED:
        raise HTTPException(
            status_code=403, detail="execution is disabled (PIPELINE_EXECUTE_ALLOWED=false)",
        )
    try:
        result = await run_pipeline(req.message, llm=get_llm(), mcp=get_mcp(), execute=req.execute)
    except PipelineError as exc:
        return JSONResponse(status_code=502, content=exc.response.model_dump(mode="json"))
    return JSONResponse(status_code=200, content=result.model_dump(mode="json"))


@app.post("/chat/single-shot", response_model=ChatReply)
async def chat_single_shot(req: SingleShotRequest) -> ChatReply:
    reply = await run_agent(req.message, MCP_SERVER_URL)
    return ChatReply(reply=reply)


_jobs = JobStore()


class JobRequest(BaseModel):
    message: str
    execute: bool = False
    mode: Literal["4stage", "single-shot"] = "4stage"


class JobAccepted(BaseModel):
    job_id: str
    status: str = "running"


async def _single_shot(message: str) -> str:
    return await run_agent(message, MCP_SERVER_URL)


@app.post("/jobs", status_code=202, response_model=JobAccepted)
async def create_job(req: JobRequest) -> JobAccepted:
    if req.execute and not EXECUTE_ALLOWED:
        raise HTTPException(
            status_code=403, detail="execution is disabled (PIPELINE_EXECUTE_ALLOWED=false)",
        )
    job = _jobs.create(req.message, req.execute and req.mode == "4stage", req.mode)
    job.task = asyncio.create_task(run_job(
        job, llm=get_llm(), mcp=get_mcp(), runner=run_pipeline, single_shot=_single_shot,
    ))
    log.info("job %s accepted (mode=%s, execute=%s)", job.id, req.mode, job.execute)
    return JobAccepted(job_id=job.id)


@app.get("/jobs/{job_id}", response_model=JobView)
async def get_job(job_id: str) -> JobView:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    return job.view()


class ExecuteRequest(BaseModel):
    approved_steps: list[int] = Field(default_factory=list)


@app.post("/jobs/{job_id}/execute", response_model=JobView, responses={502: {"model": JobView}})
async def execute_job(job_id: str, req: ExecuteRequest) -> JSONResponse:
    if not EXECUTE_ALLOWED:
        raise HTTPException(
            status_code=403, detail="execution is disabled (PIPELINE_EXECUTE_ALLOWED=false)",
        )
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    if job.status not in ("done", "error") or job.response is None or job.response.proposal is None:
        raise HTTPException(status_code=409, detail="job has no finished proposal to execute")
    if job.executing or job.response.execution:
        raise HTTPException(status_code=409, detail="job was already executed")
    job.executing = True  # set before the first await: closes the double-execute race
    try:
        await execute_proposal(job.response, mcp=get_mcp(), approved=set(req.approved_steps))
    except PipelineError:
        # The proposal stands (status stays "done"); a failed execute may be retried.
        return JSONResponse(status_code=502, content=job.view().model_dump(mode="json"))
    finally:
        job.executing = False
    return JSONResponse(status_code=200, content=job.view().model_dump(mode="json"))
