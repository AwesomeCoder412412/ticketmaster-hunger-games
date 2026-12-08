"""Ticket-booking origin server.

A deliberately capacity-limited FastAPI app: every page does a fixed amount of
CPU work (a busy-wait), and the server runs as one uvicorn worker pinned to one
core, so its capacity is set by design rather than by the host machine.
Inventory lives in Redis and is decremented atomically, so tickets can never
be oversold.
"""
import os
import time

import redis.asyncio as redis
from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

WORK_MS = {
    "home": float(os.getenv("WORK_HOME_MS", "10")),
    "event": float(os.getenv("WORK_EVENT_MS", "30")),
    "reserve": float(os.getenv("WORK_RESERVE_MS", "60")),
}

r = redis.Redis(host=os.getenv("REDIS_HOST", "redis"), decode_responses=True)
app = FastAPI()


def spin(ms: float) -> None:
    """Burn CPU for `ms` milliseconds (blocks the event loop on purpose)."""
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        pass


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.get("/api/home")
async def home():
    spin(WORK_MS["home"])
    return {"events": [{"id": 1, "name": "The Eras Tour (simulated)"}]}


@app.get("/api/event/{event_id}")
async def event(event_id: int):
    spin(WORK_MS["event"])
    remaining = await r.get("inv")
    return {"id": event_id, "remaining": int(remaining or 0)}


@app.post("/api/reserve")
async def reserve(x_wr_token: str | None = Header(default=None)):
    spin(WORK_MS["reserve"])
    # Behind the waiting room, one admission token buys one reservation.
    if x_wr_token:
        first_use = await r.set(f"used:{x_wr_token}", 1, nx=True, ex=900)
        if not first_use:
            return JSONResponse({"ok": False, "reason": "token_used"}, status_code=409)
    left = await r.decr("inv")
    if left < 0:
        await r.incr("inv")
        return JSONResponse({"ok": False, "reason": "sold_out"}, status_code=410)
    await r.incr("sold")
    return {"ok": True, "remaining": left}
