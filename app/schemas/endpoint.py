from pydantic import BaseModel, HttpUrl
from uuid import UUID
from datetime import datetime
from typing import Optional


class EndpointCreate(BaseModel):
    url: HttpUrl
    description: Optional[str] = None


class EndpointResponse(BaseModel):
    id: UUID
    url: HttpUrl
    description: Optional[str] = None
    secret_key: str
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True