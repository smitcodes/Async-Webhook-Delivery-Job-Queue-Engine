from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.db.models import Event
from app.schemas.event import EventResponse
from app.workers.celery_app import celery_app

router = APIRouter()


@router.get(
    "/dlq",
    response_model=dict[str, Any],
    summary="List dead-letter events",
)
async def list_dlq(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    endpoint_id: UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """List dead-letter (DEAD_LETTER) events with pagination."""
    query = select(Event).where(Event.status == "DEAD_LETTER")

    if endpoint_id is not None:
        query = query.where(Event.endpoint_id == endpoint_id)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query) or 0

    # Apply ordering and pagination
    query = query.order_by(Event.created_at.desc()).offset(offset).limit(limit)
    result = await db.execute(query)
    items = result.scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [EventResponse.model_validate(item) for item in items],
    }


@router.post(
    "/dlq/{event_id}/replay",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Replay a dead-letter event",
)
async def replay_dlq_event(
    event_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Re-queue a dead-letter event for delivery."""
    event = await db.get(Event, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )

    if event.status != "DEAD_LETTER":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Event status is {event.status}, not DEAD_LETTER",
        )

    # Reset event state
    event.status = "PENDING"
    event.retry_count = 0
    event.next_retry_at = None
    await db.commit()
    await db.refresh(event)

    # Enqueue delivery task
    celery_app.send_task("deliver_webhook", args=[str(event.id)])

    return {
        "id": str(event.id),
        "endpoint_id": str(event.endpoint_id),
        "event_type": event.event_type,
        "payload": event.payload,
        "idempotency_key": event.idempotency_key,
        "status": event.status,
        "retry_count": event.retry_count,
        "max_retries": event.max_retries,
        "next_retry_at": event.next_retry_at,
        "created_at": event.created_at,
        "updated_at": event.updated_at,
        "message": "Event re-queued for delivery",
    }