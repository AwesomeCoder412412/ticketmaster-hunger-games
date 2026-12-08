"""Virtual waiting room (modelled on Cloudflare Waiting Room).

Clients POST /queue/join and receive a signed token carrying their queue
position. They poll GET /queue/status until admitted. A separate admitter
process (admitter.py) admits users from the front of the queue at a fixed rate,
skipping users who stopped polling (abandoned). NGINX calls GET /check via
auth_request before letting a request through to the origin.

Redis keys:
  wr:seq           INCR counter -> queue position
  wr:waiting       ZSET position -> position (users still waiting)
  wr:seen          HASH position -> last poll time (epoch seconds)
  wr:adm:<pos>     admitted marker, expires after SESSION_S
"""
import hashlib
import hmac
import os
import time

import redis.asyncio as redis
from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse, Response

SECRET = os.getenv("WR_SECRET", "dev-secret").encode()
POLL_S = float(os.getenv("WR_POLL_S", "5"))

r = redis.Redis(host=os.getenv("REDIS_HOST", "redis"), decode_responses=True)
app = FastAPI()


def sign(pos: int) -> str:
    mac = hmac.new(SECRET, str(pos).encode(), hashlib.sha256).hexdigest()[:16]
    return f"{pos}.{mac}"


def verify(token: str | None) -> int | None:
    if not token or "." not in token:
        return None
    pos_s, mac = token.split(".", 1)
    if not pos_s.isdigit():
        return None
    good = hmac.new(SECRET, pos_s.encode(), hashlib.sha256).hexdigest()[:16]
    return int(pos_s) if hmac.compare_digest(good, mac) else None


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.post("/queue/join")
async def join():
    pos = await r.incr("wr:seq")
    pipe = r.pipeline()
    pipe.hset("wr:seen", pos, time.time())
    pipe.zadd("wr:waiting", {pos: pos})
    pipe.zrank("wr:waiting", pos)
    _, _, ahead = await pipe.execute()
    return {"token": sign(pos), "ahead": ahead, "retry_after": POLL_S}


@app.get("/queue/status")
async def status(x_wr_token: str | None = Header(default=None)):
    pos = verify(x_wr_token)
    if pos is None:
        return JSONResponse({"error": "bad_token"}, status_code=400)
    if await r.exists(f"wr:adm:{pos}"):
        return {"admitted": True}
    pipe = r.pipeline()
    pipe.hset("wr:seen", pos, time.time())
    pipe.zrank("wr:waiting", pos)
    _, ahead = await pipe.execute()
    if ahead is None:
        # Dropped as abandoned, or session expired: client must rejoin.
        return {"admitted": False, "expired": True}
    return {"admitted": False, "ahead": ahead, "retry_after": POLL_S}


@app.get("/check")
async def check(x_wr_token: str | None = Header(default=None)):
    pos = verify(x_wr_token)
    if pos is not None and await r.exists(f"wr:adm:{pos}"):
        return Response(status_code=204)
    return Response(status_code=403)
