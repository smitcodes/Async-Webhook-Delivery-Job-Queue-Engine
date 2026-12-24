# Async Webhook Delivery & Job Queue Engine

A fault-tolerant, asynchronous webhook delivery and job queue engine built with **FastAPI**, **Celery**, **Redis**, and **PostgreSQL**. Designed to decouple high-throughput HTTP event ingestion from unreliable downstream webhook consumers using idempotency keys, HMAC-SHA256 payload signing, exponential backoff retries, and a Dead-Letter Queue (DLQ).

---

## Architecture

```text
                       +----------------------+
  POST /v1/events ---> |     FastAPI (API)    | --- 202 Accepted (Immediate)
  (Idempotency-Key)    +----------+-----------+
                                  |
                  +---------------+---------------+
                  | 1. Persist Event              | 2. Enqueue Task
                  v                               v
         +-----------------+             +-----------------+
         |   PostgreSQL    |             |      Redis      |
         | (Events, DLQ,   |             | (Celery Broker) |
         |  Attempts Log)  |             +--------+--------+
         +--------+--------+                      |
                  ^                               | 3. Consume Task
                  | 5. Log Attempt /              v
                  |    Update Status     +-----------------+
                  +----------------------|  Celery Worker  |
                                         | (4 Prefork)     |
                                         +--------+--------+
                                                  |
                                                  | 4. Signed HTTP POST
                                                  |    (HMAC-SHA256 + Backoff)
                                                  v
                                         +-----------------+
                                         | Target Endpoint |
                                         | (or Chaos Mock) |
                                         +-----------------+
```

---

## Key Features

* **Decoupled Async Ingestion (`202 Accepted`)**: Persists events to PostgreSQL and dispatches delivery jobs to Redis/Celery immediately, isolating API latency from slow or failing downstream receivers.
* **Idempotency-Key Deduplication**: Enforces `Idempotency-Key` headers backed by PostgreSQL unique constraints to prevent duplicate deliveries on client retries.
* **HMAC-SHA256 Payload Signing**: Signs every outbound webhook with a per-endpoint secret key and timestamp header to protect against payload tampering and replay attacks.
* **Exponential Backoff with Jitter**: Automatically retries transient `5xx` errors and network timeouts with randomized backoff delays to prevent thundering-herd spikes.
* **Dead-Letter Queue (DLQ) & Replay**: Routes non-retryable `4xx` responses and retry-exhausted events to a DLQ with inspection and one-click replay endpoints.
* **Chaos Engineering Receiver**: Includes a containerized mock receiver (`chaos_receiver`) supporting configurable `fail_rate` and `delay_ms` query parameters to validate failure recovery end-to-end.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **API Framework** | FastAPI, Uvicorn, Pydantic v2 |
| **Task Queue & Broker** | Celery (Prefork), Redis 7 |
| **Database & Migrations** | PostgreSQL 15, SQLAlchemy 2.0 (Async ORM), Alembic |
| **HTTP Client** | `httpx` |
| **Testing & Load Benchmarking** | Pytest, `pytest-asyncio`, Locust |
| **Containerization** | Docker, Docker Compose |

---

## Quick Start

### Prerequisites
* Docker & Docker Compose

### 1. Clone & Start the Stack
```bash
git clone <your-repo-url>
cd async-webhook-delivery-engine
docker compose up --build -d
```

### 2. Verify All Services Are Healthy
```bash
docker compose ps
```
All 5 services (`webhook_api`, `webhook_worker`, `webhook_postgres`, `webhook_redis`, `chaos_receiver`) should report `Up` / `healthy`.

Interactive Swagger UI is available at: **`http://localhost:8000/docs`**

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service health check |
| `POST` | `/v1/endpoints` | Register a target webhook URL and generate an HMAC signing secret |
| `POST` | `/v1/events` | Ingest a webhook event (`Idempotency-Key` header required; returns `202 Accepted`) |
| `GET` | `/v1/events/{event_id}` | Retrieve event status, retry count, and delivery attempts |
| `GET` | `/v1/dlq` | List events currently in `DEAD_LETTER` status |
| `POST` | `/v1/dlq/{event_id}/replay` | Reset and re-enqueue a `DEAD_LETTER` event for delivery (`202 Accepted`) |

### Example Usage

**1. Register an Endpoint**
```bash
curl -X POST http://localhost:8000/v1/endpoints \
  -H "Content-Type: application/json" \
  -d '{"url": "http://chaos_receiver:9000/webhook?fail_rate=0.5", "description": "Chaos test receiver"}'
```

**2. Ingest an Event**
```bash
curl -X POST http://localhost:8000/v1/events \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: order-1042-evt-001" \
  -d '{"endpoint_id": "<ENDPOINT_ID>", "event_type": "payment.succeeded", "payload": {"order_id": 1042, "amount": 499.00}}'
```

---

## Testing & Verification

### Automated Test Suite (Pytest)
Run the full 33-test suite (unit + async API integration + worker retry/DLQ logic):
```bash
docker compose exec api pytest -v
```
**Verified Result:** `33 passed, 0 failed, 0 skipped` in `1.39s`.

### Chaos Engineering
Target the built-in `chaos_receiver` container to simulate real-world downstream failures:
* **Flaky Receiver (50% 5xx/429 failures):** `http://chaos_receiver:9000/webhook?fail_rate=0.5`
* **Slow Receiver (6s delay > 5s timeout):** `http://chaos_receiver:9000/webhook?delay_ms=6000`

Inspect live worker retries:
```bash
docker compose logs -f worker
```

---

## Load Benchmarking (Locust)

Run a 60-second headless load test with 50 concurrent users (10 users/sec ramp-up):
```bash
docker compose exec api locust -f locustfile.py --headless -u 50 -r 10 --run-time 60s --host http://localhost:8000
```

### Summary Results
* **Total Requests:** 2,039 (1,666 `POST /v1/events`)
* **Failure Rate:** **0.00%** (0 failures)
* **Sustained Throughput:** **34.05 RPS** aggregated (27.83 RPS on `/v1/events`)

See [`BENCHMARK.md`](./BENCHMARK.md) for the full percentile breakdown (P50/P95/P99) and production tuning notes.

---

## Project Structure

```text
.
├── alembic/                 # Database migrations
├── app/
│   ├── api/v1/              # FastAPI routers (endpoints, events, dlq, health)
│   ├── core/                # HMAC-SHA256 signing & verification utilities
│   ├── db/                  # Async & sync SQLAlchemy session management
│   ├── models/              # ORM models (Endpoint, Event, DeliveryAttempt)
│   ├── schemas/             # Pydantic request/response schemas
│   ├── workers/             # Celery app configuration & delivery tasks
│   ├── config.py            # Environment settings
│   └── main.py              # FastAPI application entrypoint
├── scripts/
│   └── chaos_receiver.py    # Configurable chaos-testing webhook receiver
├── tests/                   # 33 Pytest unit & async integration tests
├── BENCHMARK.md             # Locust load-test report
├── Dockerfile               # Container image definition
├── docker-compose.yml       # 5-service orchestration
├── locustfile.py            # Locust load-testing script
└── pytest.ini               # Pytest & asyncio configuration
```