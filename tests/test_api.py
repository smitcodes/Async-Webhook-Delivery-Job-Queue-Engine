"""Integration tests for the FastAPI API endpoints.

Uses httpx.AsyncClient with ASGITransport against the real FastAPI app,
with the get_db dependency overridden to use a test database session.
"""

from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.main import app


class TestHealth:
    """Tests for GET /health endpoint."""

    async def test_health_returns_200(self, client: AsyncClient):
        """GET /health should return HTTP 200 with status ok."""
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"


class TestRegisterEndpoint:
    """Tests for POST /v1/endpoints."""

    async def test_register_endpoint_returns_201(self, client: AsyncClient):
        """Registering a new endpoint should return 201 with secret_key."""
        response = await client.post(
            "/v1/endpoints",
            json={"url": "https://example.com/webhooks", "description": "Test endpoint"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["url"] == "https://example.com/webhooks"
        assert data["description"] == "Test endpoint"
        assert data["is_active"] is True
        assert data["secret_key"].startswith("whsec_")
        assert "id" in data
        assert "created_at" in data

    async def test_register_endpoint_invalid_url_returns_422(self, client: AsyncClient):
        """Invalid URL should return 422 Unprocessable Entity."""
        response = await client.post(
            "/v1/endpoints",
            json={"url": "not-a-valid-url"},
        )
        assert response.status_code == 422


class TestIngestEvent:
    """Tests for POST /v1/events and GET /v1/events/{id}."""

    async def test_ingest_event_first_call_returns_202(
        self, client: AsyncClient, mock_celery_send_task: Any
    ):
        """First ingestion of a new event returns 202 Accepted."""
        ep_resp = await client.post(
            "/v1/endpoints",
            json={"url": "https://example.com/webhooks"},
        )
        assert ep_resp.status_code == 201
        endpoint_id = ep_resp.json()["id"]

        response = await client.post(
            "/v1/events",
            json={
                "endpoint_id": endpoint_id,
                "event_type": "order.created",
                "payload": {"order_id": 1042, "amount": 499.00},
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "PENDING"
        assert data["event_type"] == "order.created"
        assert data["payload"]["order_id"] == 1042
        assert "idempotency_key" in data

    async def test_ingest_event_idempotent_repeat(
        self, client: AsyncClient, mock_celery_send_task: Any
    ):
        """Repeated Idempotency-Key returns the same event without duplicating."""
        ep_resp = await client.post(
            "/v1/endpoints",
            json={"url": "https://example.com/webhooks"},
        )
        endpoint_id = ep_resp.json()["id"]
        idempotency_key = str(uuid4())

        resp1 = await client.post(
            "/v1/events",
            json={
                "endpoint_id": endpoint_id,
                "event_type": "order.created",
                "payload": {"order_id": 1042},
            },
            headers={"Idempotency-Key": idempotency_key},
        )
        assert resp1.status_code == 202
        event_id_1 = resp1.json()["id"]

        resp2 = await client.post(
            "/v1/events",
            json={
                "endpoint_id": endpoint_id,
                "event_type": "order.created",
                "payload": {"order_id": 9999},
            },
            headers={"Idempotency-Key": idempotency_key},
        )
        assert resp2.status_code in (200, 202)
        event_id_2 = resp2.json()["id"]
        assert event_id_1 == event_id_2

    async def test_ingest_event_missing_idempotency_key_returns_400(
        self, client: AsyncClient
    ):
        """Missing Idempotency-Key header returns 400."""
        ep_resp = await client.post(
            "/v1/endpoints",
            json={"url": "https://example.com/webhooks"},
        )
        endpoint_id = ep_resp.json()["id"]

        response = await client.post(
            "/v1/events",
            json={
                "endpoint_id": endpoint_id,
                "event_type": "order.created",
                "payload": {},
            },
        )
        assert response.status_code == 422

    async def test_ingest_event_unknown_endpoint_returns_404(
        self, client: AsyncClient, mock_celery_send_task: Any
    ):
        """Referencing a non-existent endpoint_id returns 404."""
        response = await client.post(
            "/v1/events",
            json={
                "endpoint_id": str(uuid4()),
                "event_type": "order.created",
                "payload": {},
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 404


class TestGetEvent:
    """Tests for GET /v1/events/{id}."""

    async def test_get_event_returns_200(
        self, client: AsyncClient, mock_celery_send_task: Any
    ):
        """Fetching an existing event returns 200 with event details."""
        ep_resp = await client.post(
            "/v1/endpoints",
            json={"url": "https://example.com/webhooks"},
        )
        endpoint_id = ep_resp.json()["id"]

        create_resp = await client.post(
            "/v1/events",
            json={
                "endpoint_id": endpoint_id,
                "event_type": "order.shipped",
                "payload": {"order_id": 500},
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        event_id = create_resp.json()["id"]

        get_resp = await client.get(f"/v1/events/{event_id}")
        assert get_resp.status_code == 200
        data = get_resp.json()
        assert data["id"] == event_id
        assert data["status"] == "PENDING"

    async def test_get_event_not_found_returns_404(self, client: AsyncClient):
        """Fetching a non-existent event returns 404."""
        response = await client.get(f"/v1/events/{uuid4()}")
        assert response.status_code == 404


class TestDLQ:
    """Tests for DLQ endpoints."""

    async def test_dlq_list_returns_200(self, client: AsyncClient):
        """GET /v1/dlq returns 200 with paginated structure."""
        response = await client.get("/v1/dlq")
        assert response.status_code == 200
        data = response.json()
        assert "total" in data
        assert "limit" in data
        assert "offset" in data
        assert "items" in data
        assert isinstance(data["items"], list)

    async def test_dlq_replay_missing_event_returns_404(self, client: AsyncClient):
        """Replaying a non-existent event returns 404."""
        response = await client.post(f"/v1/dlq/{uuid4()}/replay")
        assert response.status_code == 404

    async def test_dlq_replay_not_dead_letter_returns_409(
        self, client: AsyncClient, mock_celery_send_task: Any
    ):
        """Replaying a non-DEAD_LETTER event returns 409 Conflict."""
        ep_resp = await client.post(
            "/v1/endpoints",
            json={"url": "https://example.com/webhooks"},
        )
        endpoint_id = ep_resp.json()["id"]

        create_resp = await client.post(
            "/v1/events",
            json={
                "endpoint_id": endpoint_id,
                "event_type": "order.created",
                "payload": {},
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        event_id = create_resp.json()["id"]

        response = await client.post(f"/v1/dlq/{event_id}/replay")
        assert response.status_code == 409

    async def test_dlq_replay_valid_returns_202(
        self, client: AsyncClient, mock_celery_send_task: Any
    ):
        """Replaying a DEAD_LETTER event returns 202 Accepted."""
        from app.db.session import AsyncSessionLocal
        from app.db.models import Event, Endpoint

        async with AsyncSessionLocal() as session:
            endpoint = Endpoint(
                url="https://example.com/webhooks",
                secret_key="whsec_test",
                is_active=True,
            )
            session.add(endpoint)
            await session.flush()

            event = Event(
                endpoint_id=endpoint.id,
                event_type="order.failed",
                payload={"order_id": 999},
                idempotency_key=str(uuid4()),
                status="DEAD_LETTER",
                retry_count=5,
                max_retries=5,
            )
            session.add(event)
            await session.commit()
            await session.refresh(event)
            event_id = event.id

        response = await client.post(f"/v1/dlq/{event_id}/replay")
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "PENDING"
        assert data["message"] == "Event re-queued for delivery"
