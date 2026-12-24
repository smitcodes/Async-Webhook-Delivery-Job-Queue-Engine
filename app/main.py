from fastapi import FastAPI

from app.api.v1 import endpoints as endpoints_router
from app.api.v1 import events as events_router
from app.api.v1 import dlq as dlq_router
from app.config import settings


app = FastAPI(
    title=settings.APP_NAME,
    description="Async Webhook Delivery & Job Queue Engine",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)


@app.get("/health", tags=["Health"])
async def health_check():
    """Health and readiness check endpoint."""
    return {"status": "ok"}


app.include_router(
    endpoints_router.router,
    prefix=settings.API_V1_STR,
    tags=["Endpoints"],
)

app.include_router(
    events_router.router,
    prefix=settings.API_V1_STR,
    tags=["Events"],
)

app.include_router(
    dlq_router.router,
    prefix=settings.API_V1_STR,
    tags=["DLQ"],
)