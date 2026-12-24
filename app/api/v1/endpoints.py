from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.db.models import Endpoint
from app.schemas.endpoint import EndpointCreate, EndpointResponse

router = APIRouter()


@router.post(
    "/endpoints",
    response_model=EndpointResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a webhook endpoint",
)
async def register_endpoint(
    endpoint_in: EndpointCreate,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Register a new third-party webhook destination URL.

    Generates a per-endpoint `secret_key` used for HMAC-SHA256 payload signing.
    """
    secret_key = f"whsec_{uuid4().hex}"

    db_endpoint = Endpoint(
        url=str(endpoint_in.url),
        description=endpoint_in.description,
        secret_key=secret_key,
    )
    db.add(db_endpoint)
    await db.commit()
    await db.refresh(db_endpoint)

    return db_endpoint


@router.get(
    "/endpoints/{endpoint_id}",
    response_model=EndpointResponse,
    summary="Get a registered webhook endpoint",
)
async def get_endpoint(
    endpoint_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Fetch a registered webhook endpoint by ID."""
    endpoint = await db.get(Endpoint, endpoint_id)
    if not endpoint:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Endpoint not found",
        )
    return endpoint