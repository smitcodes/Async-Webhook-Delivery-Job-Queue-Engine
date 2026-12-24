import json
import logging
import random
from datetime import datetime, timezone, timedelta
from uuid import UUID

import httpx
from sqlalchemy import select

from app.workers.celery_app import celery_app
from app.db.session import SyncSessionLocal
from app.db.models import Event, Endpoint, DeliveryAttempt
from app.utils.crypto import sign_payload

logger = logging.getLogger(__name__)


def _truncate(text: str | None, max_len: int = 1000) -> str | None:
    if text is None:
        return None
    return text[:max_len]


@celery_app.task(name="deliver_webhook")
def deliver_webhook(event_id: str) -> None:
    """Deliver a webhook event to its target endpoint."""
    event_uuid = UUID(event_id)

    with SyncSessionLocal() as db:
        event = db.get(Event, event_uuid)
        if not event:
            logger.warning("Event %s not found, skipping delivery", event_id)
            return

        endpoint = db.get(Endpoint, event.endpoint_id)
        if not endpoint or not endpoint.is_active:
            logger.warning(
                "Endpoint %s not found or inactive for event %s, skipping",
                event.endpoint_id, event_id,
            )
            return

        outbound_body = json.dumps(
            {
                "id": str(event.id),
                "event_type": event.event_type,
                "created_at": event.created_at.isoformat() if event.created_at else None,
                "payload": event.payload,
            },
            separators=(",", ":"),
        )

        signature_header, timestamp = sign_payload(outbound_body, endpoint.secret_key)

        headers = {
            "Content-Type": "application/json",
            "X-Webhook-Event-ID": str(event.id),
            "X-Webhook-Signature": signature_header,
        }

        start_time = datetime.now(timezone.utc)
        http_status = None
        response_body = None
        error_message = None

        try:
            resp = httpx.post(
                endpoint.url,
                headers=headers,
                content=outbound_body,
                timeout=5.0,
            )
            http_status = resp.status_code
            response_body = _truncate(resp.text)
            latency_ms = int(
                (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
            )

            if 200 <= http_status < 300:
                event.status = "DELIVERED"
                event.next_retry_at = None
                db.add(
                    DeliveryAttempt(
                        event_id=event.id,
                        attempt_number=event.retry_count + 1,
                        http_status=http_status,
                        response_body=response_body,
                        error_message=None,
                        latency_ms=latency_ms,
                    )
                )
                db.commit()
                logger.info(
                    "Event %s delivered successfully (HTTP %d, %d ms)",
                    event_id, http_status, latency_ms,
                )
                return

            if 400 <= http_status < 500 and http_status not in (408, 429):
                event.status = "DEAD_LETTER"
                db.add(
                    DeliveryAttempt(
                        event_id=event.id,
                        attempt_number=event.retry_count + 1,
                        http_status=http_status,
                        response_body=response_body,
                        error_message=None,
                        latency_ms=latency_ms,
                    )
                )
                db.commit()
                logger.warning(
                    "Event %s dead-lettered (HTTP %d, non-retryable)",
                    event_id, http_status,
                )
                return

            # Transient failure: 5xx, 408, 429
            event.retry_count += 1
            db.add(
                DeliveryAttempt(
                    event_id=event.id,
                    attempt_number=event.retry_count,
                    http_status=http_status,
                    response_body=response_body,
                    error_message=None,
                    latency_ms=latency_ms,
                )
            )

            if event.retry_count < event.max_retries:
                delay = 1 * (3 ** (event.retry_count - 1)) * random.uniform(0.8, 1.2)
                event.status = "FAILED"
                event.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
                db.commit()
                deliver_webhook.apply_async(args=[str(event.id)], countdown=delay)
                logger.info(
                    "Event %s retry %d/%d scheduled in %.1fs (HTTP %d)",
                    event_id, event.retry_count, event.max_retries,
                    delay, http_status,
                )
            else:
                event.status = "DEAD_LETTER"
                db.commit()
                logger.warning(
                    "Event %s dead-lettered after %d retries (HTTP %d)",
                    event_id, event.retry_count, http_status,
                )

        except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError, OSError) as exc:
            latency_ms = int(
                (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
            )
            error_message = str(exc)[:1000]

            event.retry_count += 1
            db.add(
                DeliveryAttempt(
                    event_id=event.id,
                    attempt_number=event.retry_count,
                    http_status=None,
                    response_body=None,
                    error_message=error_message,
                    latency_ms=latency_ms,
                )
            )

            if event.retry_count < event.max_retries:
                delay = 1 * (3 ** (event.retry_count - 1)) * random.uniform(0.8, 1.2)
                event.status = "FAILED"
                event.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
                db.commit()
                deliver_webhook.apply_async(args=[str(event.id)], countdown=delay)
                logger.info(
                    "Event %s retry %d/%d scheduled in %.1fs (error: %s)",
                    event_id, event.retry_count, event.max_retries,
                    delay, error_message,
                )
            else:
                event.status = "DEAD_LETTER"
                db.commit()
                logger.warning(
                    "Event %s dead-lettered after %d retries (error: %s)",
                    event_id, event.retry_count, error_message,
                )
