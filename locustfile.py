from locust import HttpUser, task, between
from uuid import uuid4


class WebhookIngestionUser(HttpUser):
    """Load test user for the Async Webhook Delivery Engine."""

    def on_start(self):
        """Register a webhook endpoint at startup."""
        self.endpoint_id = self.client.post(
            "/v1/endpoints",
            json={"url": "http://chaos_receiver:9000/webhook"},
        ).json()["id"]

    @task(5)
    def ingest_event(self):
        """Send a webhook event with unique Idempotency-Key."""
        self.client.post(
            "/v1/events",
            json={
                "endpoint_id": self.endpoint_id,
                "event_type": "order.created",
                "payload": {"order_id": 1042, "amount": 499.00},
            },
            headers={"Idempotency-Key": str(uuid4())},
        )

    @task(1)
    def health_check(self):
        """Check the health endpoint."""
        self.client.get("/health")
