# FixHome AI Service
import asyncio
import hmac

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.exceptions import AIServiceException, ai_exception_handler
from app.api.v1.router import api_router
from app.web.routes import router as web_router
from app.services.pipeline import part_prices, service_catalog
from app.services.pipeline.corpus import get_corpus


def _assert_the_corpus_shipped() -> None:
    """Refuse to start rather than answer from an empty corpus.

    The corpus reaches the rented box as files inside the image, and a build
    that leaves them out is invisible at runtime: retrieval returns nothing,
    every answer degrades into a clarifying question, the health check is green
    and the service looks like it is working. The same reasoning as the
    entrypoint refusing to start on a stub detector, which would have answered
    every photograph with the same appliance.

    Cheap to check and it only runs once, so it runs at startup rather than
    being something somebody remembers to verify after a deploy.
    """
    chunks = get_corpus()
    if len(chunks) < 1000:
        raise RuntimeError(
            f"Kho tri thức chỉ có {len(chunks)} đoạn, phải có vài nghìn. "
            "app/data/knowledge/ không vào được image — kiểm tra .dockerignore."
        )


_assert_the_corpus_shipped()

app = FastAPI(
    title="FixHome AI Service",
    description="AI-powered diagnosis service for home repair & maintenance",
    version="0.1.0",
)

# Exception handlers
app.add_exception_handler(AIServiceException, ai_exception_handler)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type", "X-API-Key"],
)

# Paths that only describe the service. Hidden once a key is set: they are a map
# of the API and a free chat box on a public port.
_HIDDEN_WITH_KEY = ("/docs", "/redoc", "/openapi.json", "/chat")


@app.middleware("http")
async def _require_the_backend_key(request: Request, call_next):
    """Only Backend may call the model (05/12/2026).

    Read per request rather than at import, so a test can set the key and the
    service behaves exactly as before while it is empty. /health stays open:
    Backend and the GPU tools read it to know whether the model is attached,
    and it carries nothing secret."""
    key = settings.SERVICE_API_KEY.strip()
    path = request.url.path.rstrip("/") or "/"
    if not key or path == "/health":
        return await call_next(request)
    if any(path == hidden or path.startswith(hidden + "/") for hidden in _HIDDEN_WITH_KEY):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    given = request.headers.get("x-api-key", "")
    if not hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8")):
        return JSONResponse(status_code=401, content={"detail": "Missing or invalid API key"})
    return await call_next(request)


@app.on_event("startup")
async def _follow_the_service_catalog() -> None:
    """Keep up with the services Backend sells, without a redeploy.

    Off unless BACKEND_CATALOG_URL is set, so tests and a laptop run on the
    static mapping exactly as before. See `service_catalog`."""
    if settings.BACKEND_CATALOG_URL:
        asyncio.get_running_loop().create_task(
            service_catalog.refresh_forever(
                settings.BACKEND_CATALOG_URL,
                settings.CATALOG_REFRESH_SECONDS,
                settings.CATALOG_TIMEOUT_SECONDS,
            )
        )
        # Part prices from the same Backend (`…/parts/prices`), for the top
        # of each estimate. See `part_prices`.
        parts_url = part_prices.url_from_catalog(settings.BACKEND_CATALOG_URL)
        if parts_url:
            asyncio.get_running_loop().create_task(
                part_prices.refresh_forever(
                    parts_url, settings.CATALOG_REFRESH_SECONDS, settings.CATALOG_TIMEOUT_SECONDS
                )
            )


# Include API routes
app.include_router(api_router)
# The page the service serves about itself, at /chat on the same port the API
# answers on. A rented box publishes one port, and "send the team a link" only
# works if the link is that one.
app.include_router(web_router)


@app.get("/health", tags=["Health"])
async def health_check():
    """Whether the two models are actually loaded, not merely whether it replies.

    "Is Qwen running, is YOLO running" took reading vLLM's throughput log and
    then sending photographs of five appliances to prove the detector was not a
    stub, because a service answering with a stub detector and a stub model
    looks exactly like a healthy one from here: 200, engine "local", no clue.

    Neither field asserts the model is any good. They say a real one is
    attached, which is the question that could not be answered from outside.
    """
    return {
        "status": "ok",
        "service": "fixhome-ai-service",
        "engine": settings.AI_ENGINE,
        "version": "0.1.0",
        "vlm": {
            "attached": bool(settings.VLM_BASE_URL),
            "model": settings.VLM_MODEL_NAME if settings.VLM_BASE_URL else None,
        },
        # Whether, not which. An older test forbids the word "weights" in this
        # response and it is right to: the endpoint is public on a rented box,
        # and a filename is a fact about the filesystem that a health check has
        # no reason to publish.
        "detector": {"attached": bool(settings.YOLO_WEIGHTS_PATH)},
        "knowledge": {"chunks": len(get_corpus())},
        # How many of Backend's services are being followed live; 0 means the
        # static mapping is in use (no URL, or Backend not reached yet).
        "catalog": {"liveServices": len(service_catalog.current().services)},
    }
