import logging
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.routers import approval_requests, health

settings = get_settings()

logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("approval_service")

app = FastAPI(
    title="approval-service",
    description="Сервис согласования контента перед публикацией.",
    version="1.0.0",
)

app.include_router(health.router)
app.include_router(approval_requests.router)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    """
    Assigns a request id for tracing and logs method/path/status/duration.

    Deliberately logs nothing from headers or the request/response body, so
    the Authorization token, and any business payload that might contain
    free-text reasons/comments, never reaches the logs.
    """
    request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex
    request.state.request_id = request_id
    start = time.monotonic()

    response = await call_next(request)

    duration_ms = round((time.monotonic() - start) * 1000, 2)
    response.headers["X-Request-Id"] = request_id
    logger.info(
        f"request_id={request_id} {request.method} {request.url.path} "
        f"status={response.status_code} duration_ms={duration_ms}"
    )
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or "-"
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.__class__.__name__, "message": str(exc.detail), "requestId": request_id},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or "-"
    # Never leak internal exception details (which could include DB
    # connection strings, stack frames, etc.) to API consumers.
    logger.exception(f"unhandled_error request_id={request_id}")
    return JSONResponse(
        status_code=500,
        content={"error": "InternalServerError", "message": "internal server error", "requestId": request_id},
    )
