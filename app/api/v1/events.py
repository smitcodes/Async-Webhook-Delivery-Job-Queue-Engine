from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Header, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.db.models import Endpoint, Event
from app.schemas.event import EventCreate, EventResponse
from app.workers.celery_app import celery_app

router = APIRouter()


@router.post(
    "/events",
    response_model=EventResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest and enqueue a webhook event",
)
async def ingest_event(
    event_in: EventCreate,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Accept an incoming event, ensure idempotency, and stage delivery.

    - On first ingestion: persists event as `PENDING`, returns 202 Accepted.
    - On duplicate `Idempotency-Key`: returns the existing event record.
    """
    # Check for existing event by idempotency key
    existing = await db.execute(
        select(Event).where(Event.idempotency_key == idempotency_key)
    )
    existing_event = existing.scalar_one_or_none()

    if existing_event:
        return existing_event

    # Verify endpoint exists
    endpoint = await db.get(Endpoint, event_in.endpoint_id)
    if not endpoint:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Endpoint not found",
        )

    db_event = Event(
        endpoint_id=event_in.endpoint_id,
        event_type=event_in.event_type,
        payload=event_in.payload,
        idempotency_key=idempotency_key,
        status="PENDING",
    )
    db.add(db_event)
    await db.commit()
    await db.refresh(db_event)

    # Enqueue delivery task
    celery_app.send_task("deliver_webhook", args=[str(db_event.id)])

    return db_event


@router.get(
    "/events/{event_id}",
    response_model=EventResponse,
    summary="Get event status and details",
)
async def get_event(
    event_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Fetch an event and its delivery state by ID."""
    event = await db.get(Event, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    return event