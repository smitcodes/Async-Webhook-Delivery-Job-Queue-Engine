"""Unit tests for the deliver_webhook Celery task.

Mocks httpx.post and SyncSessionLocal to test delivery logic without
requiring a real database or HTTP endpoint.
"""

from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest

from app.workers.tasks import deliver_webhook


class TestDeliverWebhook:
    """Unit tests for deliver_webhook task."""

    def _make_mock_event(
        self,
        status: str = "PENDING",
        retry_count: int = 0,
        max_retries: int = 5,
        endpoint_id: UUID | None = None,
    ) -> MagicMock:
        """Create a mock Event object."""
        event = MagicMock()
        event.id = uuid4()
        event.endpoint_id = endpoint_id or uuid4()
        event.event_type = "order.created"
        event.created_at = datetime.now(timezone.utc)
        event.payload = {"order_id": 1042}
        event.status = status
        event.retry_count = retry_count
        event.max_retries = max_retries
        event.next_retry_at = None
        return event

    def _make_mock_endpoint(
        self,
        is_active: bool = True,
        secret_key: str = "whsec_test123",
    ) -> MagicMock:
        """Create a mock Endpoint object."""
        endpoint = MagicMock()
        endpoint.id = uuid4()
        endpoint.url = "https://example.com/webhook"
        endpoint.secret_key = secret_key
        endpoint.is_active = is_active
        return endpoint

    def _make_mock_db(self, event: MagicMock, endpoint: MagicMock) -> MagicMock:
        """Create a mock database session."""
        db = MagicMock()
        db.get.side_effect = lambda model, ident: (
            event if model.__name__ == "Event" else endpoint
        )
        return db

    def test_200_returns_delivered(self):
        """HTTP 200 response sets event status to DELIVERED."""
        event = self._make_mock_event(status="PENDING")
        endpoint = self._make_mock_endpoint()
        db = self._make_mock_db(event, endpoint)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = '{"status": "ok"}'

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post", return_value=mock_response), \
             patch("app.workers.tasks.deliver_webhook.apply_async") as mock_apply:
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        assert event.status == "DELIVERED"
        assert event.next_retry_at is None
        db.add.assert_called()
        db.commit.assert_called()
        mock_apply.assert_not_called()

    def test_400_returns_dead_letter_immediately(self):
        """HTTP 400 (non-retryable) sets status to DEAD_LETTER without retry."""
        event = self._make_mock_event(status="PENDING", retry_count=0)
        endpoint = self._make_mock_endpoint()
        db = self._make_mock_db(event, endpoint)

        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.text = "Bad Request"

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post", return_value=mock_response), \
             patch("app.workers.tasks.deliver_webhook.apply_async") as mock_apply:
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        assert event.status == "DEAD_LETTER"
        assert event.retry_count == 0
        mock_apply.assert_not_called()

    def test_500_increments_retry_and_schedules(self):
        """HTTP 500 increments retry_count, sets FAILED + next_retry_at, schedules retry."""
        event = self._make_mock_event(status="PENDING", retry_count=0, max_retries=5)
        endpoint = self._make_mock_endpoint()
        db = self._make_mock_db(event, endpoint)

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post", return_value=mock_response), \
             patch("app.workers.tasks.deliver_webhook.apply_async") as mock_apply, \
             patch("app.workers.tasks.random.uniform", return_value=1.0):
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        assert event.status == "FAILED"
        assert event.retry_count == 1
        assert event.next_retry_at is not None
        mock_apply.assert_called_once()
        args, kwargs = mock_apply.call_args
        assert kwargs["args"] == [str(event.id)]
        assert "countdown" in kwargs

    def test_timeout_increments_retry_and_schedules(self):
        """httpx.TimeoutException increments retry_count and schedules retry."""
        event = self._make_mock_event(status="PENDING", retry_count=0, max_retries=5)
        endpoint = self._make_mock_endpoint()
        db = self._make_mock_db(event, endpoint)

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post", side_effect=httpx.TimeoutException("timeout")), \
             patch("app.workers.tasks.deliver_webhook.apply_async") as mock_apply, \
             patch("app.workers.tasks.random.uniform", return_value=1.0):
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        assert event.status == "FAILED"
        assert event.retry_count == 1
        assert event.next_retry_at is not None
        mock_apply.assert_called_once()

    def test_exhausted_retries_goes_to_dead_letter(self):
        """When retry_count >= max_retries, status becomes DEAD_LETTER."""
        event = self._make_mock_event(
            status="PENDING", retry_count=4, max_retries=5
        )
        endpoint = self._make_mock_endpoint()
        db = self._make_mock_db(event, endpoint)

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post", return_value=mock_response), \
             patch("app.workers.tasks.deliver_webhook.apply_async") as mock_apply:
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        assert event.status == "DEAD_LETTER"
        assert event.retry_count == 5
        mock_apply.assert_not_called()

    def test_event_not_found_exits_cleanly(self):
        """If event is not found, task exits without error."""
        db = MagicMock()
        db.get.return_value = None

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post") as mock_post:
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(uuid4()))

        mock_post.assert_not_called()

    def test_inactive_endpoint_exits_cleanly(self):
        """If endpoint is inactive, task exits without delivery."""
        event = self._make_mock_event()
        endpoint = self._make_mock_endpoint(is_active=False)
        db = self._make_mock_db(event, endpoint)

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post") as mock_post:
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        mock_post.assert_not_called()

    def test_delivery_attempt_logged_on_success(self):
        """A DeliveryAttempt row is added on successful delivery."""
        event = self._make_mock_event(status="PENDING", retry_count=0)
        endpoint = self._make_mock_endpoint()
        db = self._make_mock_db(event, endpoint)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = '{"status": "ok"}'

        with patch("app.workers.tasks.SyncSessionLocal") as mock_session_local, \
             patch("app.workers.tasks.httpx.post", return_value=mock_response):
            mock_session_local.return_value.__enter__.return_value = db
            deliver_webhook(str(event.id))

        added_objects = [call.args[0] for call in db.add.call_args_list]
        delivery_attempts = [
            obj for obj in added_objects
            if obj.__class__.__name__ == "DeliveryAttempt"
        ]
        assert len(delivery_attempts) == 1
        attempt = delivery_attempts[0]
        assert attempt.http_status == 200
        assert attempt.latency_ms is not None
        assert attempt.error_message is None
