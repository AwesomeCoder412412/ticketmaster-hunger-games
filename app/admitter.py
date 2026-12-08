"""Waiting-room admitter: lets users in from the front of the queue at a fixed
rate (WR_RATE admissions/second), FIFO by queue position.

Users whose last poll is older than WR_ABANDON_S are treated as having left
and are dropped without using up an admission slot. Unused credit is capped at
one second's worth so that an idle queue does not bank a burst.
"""
import os
import time

import redis

RATE = float(os.getenv("WR_RATE", "7"))
SESSION_S = int(float(os.getenv("WR_SESSION_S", "60")))
ABANDON_S = float(os.getenv("WR_ABANDON_S", str(2.5 * float(os.getenv("WR_POLL_S", "5")))))
TICK_S = 0.1

r = redis.Redis(host=os.getenv("REDIS_HOST", "redis"), decode_responses=True)


def main() -> None:
    credit = 0.0
    last = time.monotonic()
    while True:
        time.sleep(TICK_S)
        now_m = time.monotonic()
        credit = min(credit + RATE * (now_m - last), max(RATE, 1.0))
        last = now_m
        while credit >= 1.0:
            popped = r.zpopmin("wr:waiting", 1)
            if not popped:
                break
            pos = int(popped[0][0])
            seen = r.hget("wr:seen", pos)
            r.hdel("wr:seen", pos)
            if seen is None or time.time() - float(seen) > ABANDON_S:
                r.incr("wr:dropped")
                continue  # abandoned: skip without consuming credit
            r.set(f"wr:adm:{pos}", 1, ex=SESSION_S)
            r.incr("wr:admitted")
            credit -= 1.0


if __name__ == "__main__":
    main()
