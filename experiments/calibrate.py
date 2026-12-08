#!/usr/bin/env python3
"""Measure origin capacity (buyer journeys/s) with no defense.

Runs closed-loop Saturator users (back-to-back journeys, no think time) at
several concurrency levels and reports the completed-reservation rate over the
last 40 s of each 60 s run. Capacity = the plateau of that rate.
"""
import json
import os
import subprocess
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "calibration"


def sh(cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, **kw)


def main():
    env = dict(os.environ, MODE="none")
    rows = []
    for users in (5, 20, 50, 100):
        d = OUT / f"u{users}"
        d.mkdir(parents=True, exist_ok=True)
        sh(["docker", "compose", "up", "-d", "--force-recreate", "redis", "app", "waitroom", "nginx"], env=env)
        time.sleep(3)
        sh(["docker", "compose", "exec", "-T", "redis", "redis-cli", "SET", "inv", "1000000"])
        sh(["docker", "compose", "run", "--rm", "-T", "-e", "CALIBRATE=1", "-e", "MODE=none",
            "-e", f"OUT_DIR=/data/raw/calibration/u{users}", "locust", "-f", "locustfile.py",
            "Saturator", "--headless", "-u", str(users), "-r", str(users), "--run-time", "60s",
            "--processes", "2", "--only-summary", "--loglevel", "ERROR"], env=env)
        rq = pd.concat(pd.read_csv(f) for f in d.glob("requests_*.csv"))
        rq["t"] -= rq["t"].min()
        rq["t_done"] = rq["t"] + rq["latency_s"]
        ok = rq[(rq["name"] == "reserve") & (rq["status"] == 200) & (rq["t_done"] >= 20) & (rq["t_done"] < 60)]
        pages = rq[(rq["t"] >= 20) & (rq["t"] < 60)]
        row = {"users": users, "journeys_per_s": len(ok) / 40.0,
               "p95_latency_s": float(pages["latency_s"].quantile(0.95)),
               "frac_failed": float((pages["status"] != 200).mean())}
        print(row, flush=True)
        rows.append(row)
    pd.DataFrame(rows).to_csv(OUT / "calibration.csv", index=False)
    (OUT / "meta.json").write_text(json.dumps({"date": time.strftime("%Y-%m-%d %H:%M"), "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
