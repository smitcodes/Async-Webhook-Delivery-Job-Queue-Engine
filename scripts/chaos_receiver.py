import asyncio
import random
from typing import Optional

from fastapi import Body, FastAPI, Header, Query, status
from fastapi.responses import JSONResponse

from app.utils.crypto import verify_signature

app = FastAPI(title="Chaos Webhook Receiver", host="0.0.0.0", port=9000)


@app.post("/webhook")
async def webhook(
    request_body: bytes = Body(),
    x_signature: Optional[str] = Header(None, alias="X-Webhook-Signature"),
    fail_rate: float = Query(0.0, ge=0.0, le=1.0),
    delay_ms: int = Query(0, ge=0),
    status_code: Optional[int] = Query(None),
    secret: Optional[str] = Query(None),
):
    """Flaky third-party webhook consumer for chaos testing."""

    # Optional signature verification
    if secret is not None:
        try:
            valid = verify_signature(request_body, x_signature or "", secret)
            if not valid:
                return JSONResponse(status_code=401, content={"detail": "Invalid signature"})
        except Exception:
            return JSONResponse(status_code=401, content={"detail": "Signature verification error"})

    # Force specific status code
    if status_code is not None:
        return JSONResponse(status_code=status_code, content={"status": status_code})

    # Random failure
    if random.random() < fail_rate:
        # 50/50 between 500 and 429 on failure
        code = 500 if random.random() < 0.5 else 429
        return JSONResponse(status_code=code, content={"error": f"Simulated {code}"})

    # Simulated delay
    if delay_ms > 0:
        await asyncio.sleep(delay_ms / 1000.0)

    return JSONResponse(content={"received": True})
