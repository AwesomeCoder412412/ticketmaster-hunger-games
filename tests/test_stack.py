"""Integration tests against the running Docker stack (MODE is switched per test).

Run with:  .venv/bin/pytest -q tests/
"""
import asyncio
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://localhost:8080"


def sh(*cmd, env=None):
    return subprocess.run(cmd, cwd=ROOT, env=env, check=True, capture_output=True, text=True).stdout


def stack(mode, **env_over):
    env = dict(os.environ, MODE=mode, **{k: str(v) for k, v in env_over.items()})
    sh("docker", "compose", "up", "-d", "--force-recreate", "redis", "app", "waitroom", "nginx", env=env)
    for _ in range(60):
        try:
            if httpx.get(f"{BASE}/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.5)
    sh("docker", "compose", "exec", "-T", "redis", "redis-cli", "FLUSHALL")


def redis(*args):
    return sh("docker", "compose", "exec", "-T", "redis", "redis-cli", *args).strip()


def test_no_oversell_under_concurrency():
    stack("none")
    redis("SET", "inv", "25")

    async def go():
        async with httpx.AsyncClient(base_url=BASE, timeout=60,
                                     limits=httpx.Limits(max_connections=100)) as c:
            return await asyncio.gather(*[c.post("/api/reserve", headers={"X-Client-IP": f"10.9.0.{i % 250}"})
                                          for i in range(100)])
    codes = [r.status_code for r in asyncio.run(go())]
    assert codes.count(200) == 25
    assert codes.count(410) == 75
    assert redis("GET", "inv") == "0"
    assert redis("GET", "sold") == "25"


def test_rate_limit_is_per_address():
    stack("ratelimit", RL_RATE="1r/s", RL_BURST=5)
    same = [httpx.get(f"{BASE}/api/home", headers={"X-Client-IP": "10.1.1.1"}).status_code for _ in range(12)]
    assert same[:6] == [200] * 6          # 1 + burst of 5
    assert 429 in same[6:]
    other = [httpx.get(f"{BASE}/api/home", headers={"X-Client-IP": f"10.2.2.{i}"}).status_code for i in range(12)]
    assert other == [200] * 12             # different addresses are independent


def test_waitroom_gate_fifo_and_one_purchase_per_token():
    stack("waitroom", WR_RATE=2, WR_POLL_S=1)
    redis("SET", "inv", "100")
    assert httpx.get(f"{BASE}/api/home").status_code == 403          # no token
    assert httpx.get(f"{BASE}/api/home", headers={"X-WR-Token": "5.deadbeef"}).status_code == 403  # forged
    tokens = [httpx.post(f"{BASE}/queue/join").json()["token"] for _ in range(6)]
    admitted_order = []
    t_end = time.time() + 15
    while len(admitted_order) < 6 and time.time() < t_end:
        for tok in tokens:
            if tok in admitted_order:
                continue
            if httpx.get(f"{BASE}/queue/status", headers={"X-WR-Token": tok}).json().get("admitted"):
                admitted_order.append(tok)
        time.sleep(0.2)
    assert admitted_order == tokens                                     # FIFO
    h = {"X-WR-Token": tokens[0]}
    assert httpx.get(f"{BASE}/api/home", headers=h).status_code == 200
    assert httpx.post(f"{BASE}/api/reserve", headers=h).status_code == 200
    assert httpx.post(f"{BASE}/api/reserve", headers=h).status_code == 409  # one purchase per admission


def test_waitroom_skips_abandoned_users():
    # One admission every 4 s; a user who has not polled for 2.5 s is "abandoned".
    stack("waitroom", WR_RATE=0.25, WR_POLL_S=1)
    first = httpx.post(f"{BASE}/queue/join").json()["token"]   # keeps polling
    gone = httpx.post(f"{BASE}/queue/join").json()["token"]    # never polls again
    stay = httpx.post(f"{BASE}/queue/join").json()["token"]    # keeps polling
    t0, t_end = time.time(), time.time() + 25
    adm = {}
    while time.time() < t_end and stay not in adm:
        for tok in (first, stay):
            if tok not in adm and httpx.get(f"{BASE}/queue/status", headers={"X-WR-Token": tok}).json().get("admitted"):
                adm[tok] = time.time() - t0
        time.sleep(0.5)
    assert first in adm and stay in adm
    # `stay` gets the very next slot (~4 s after `first`): the abandoned user ahead
    # of it is skipped without consuming an admission. Without skipping, `gone`
    # would take that slot and `stay` would come ~8 s after `first`.
    assert adm[stay] - adm[first] < 6.5
    st = httpx.get(f"{BASE}/queue/status", headers={"X-WR-Token": gone}).json()
    assert not st.get("admitted") and st.get("expired")
    assert int(redis("GET", "wr:dropped")) == 1
