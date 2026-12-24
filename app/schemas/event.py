from pydantic import BaseModel
from uuid import UUID
from datetime import datetime
from typing import Any, Dict, Optional


class EventCreate(BaseModel):
    endpoint_id: UUID
    event_type: str
    payload: Dict[str, Any]


class EventResponse(BaseModel):
    id: UUID
    endpoint_id: UUID
    event_type: str
    payload: Dict[str, Any]
    idempotency_key: str
    status: str
    retry_count: int
    max_retries: int
    next_retry_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True