import asyncio
from contextlib import asynccontextmanager

from api.controllers import tag_controller
from core.schema import HealthResponse
from core.services.job_handling import init_job_handling_service
from core.services.tagging_openai import init_openai_tagging_service
from dotenv import find_dotenv, load_dotenv
from fastapi import FastAPI, Request
from typing_extensions import Literal

load_dotenv(find_dotenv())
init_openai_tagging_service()
init_job_handling_service()

MAX_CONCURRENT_REQUESTS = 5
global_semaphore: asyncio.Semaphore | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    global global_semaphore
    global_semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    from core.db import init_db
    await init_db()

    yield

    # Shutdown (add cleanup logic here if needed)


app = FastAPI(
    title="Autotagger API",
    version="1.0.1",
    description="Autotagger with openai structured output",
    redirect_slashes=False,
    lifespan=lifespan,
    servers=[
        {
            "url": "http://localhost:8000",
            "description": "Local development server",
        }
    ],
)


@app.middleware("http")
async def limit_concurrency(request: Request, call_next):
    if request.url.path == "/":
        return await call_next(request)

    if global_semaphore is None:
        return await call_next(request)

    await global_semaphore.acquire()
    try:
        response = await call_next(request)
        return response
    finally:
        global_semaphore.release()


@app.get(
    "/",
    tags=["Health"],
    summary="Service health check",
    description=(
        "Performs a basic health check of the service for API responsiveness.\n"
        "This endpoint does not process real documents."
    ),
    response_model=HealthResponse,
    responses={
        200: {
            "description": "Service is running and health checks completed",
        },
        503: {
            "description": "Service is running but one or more dependencies are unhealthy",
        },
    },
)
async def health() -> HealthResponse:
    status: Literal["Healthy", "Unhealthy"] = "Healthy"
    return HealthResponse(status=status)


app.include_router(tag_controller, prefix="/tag", tags=["tagger"])
