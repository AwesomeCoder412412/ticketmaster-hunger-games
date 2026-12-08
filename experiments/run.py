#!/usr/bin/env python3
"""Run one experiment cell, or a whole grid of them.

A run = fresh stack in the chosen defense mode -> reset Redis -> Locust
(headless, 4 processes) -> collect per-request / per-user CSVs, Locust stats,
a CPU trace from `docker stats`, and meta.json.

  python experiments/run.py --grid main            # the 3x3x5x3 main grid
  python experiments/run.py --grid special         # shared-IP + session farming
  python experiments/run.py --grid pilot           # quick 1-rep check
  python experiments/run.py --one waitroom flash 4 # a single cell
  python experiments/run.py --grid main --dry-run  # list cells only

Runs whose meta.json already exists are skipped, so an interrupted grid can be
resumed by re-running the same command.
"""
import argparse
import itertools
import json
import os
import random
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "raw"
sys.path.insert(0, str(ROOT / "experiments"))
from params import (ARRIVAL_S, CAPACITY, CONFIGS, DRAIN_S, LEVELS, LOADS,  # noqa: E402
                    MODE_ENV, PATIENCE_MAX_S, PATIENCE_MIN_S, REPS, LOCUST_PROCS)


def sh(cmd, env=None, check=True, capture=False, timeout=None):
    return subprocess.run(cmd, cwd=ROOT, env=env, check=check, timeout=timeout,
                          capture_output=capture, text=True)


def wait_http(url, timeout=60):
    t_end = time.time() + timeout
    while time.time() < t_end:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} not healthy after {timeout}s")


class CpuMonitor(threading.Thread):
    """Samples `docker stats` for every container of the project every ~2 s."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path, self.stop_flag = path, threading.Event()

    def run(self):
        with open(self.path, "w") as f:
            f.write("t,container,cpu_pct,mem\n")
            while not self.stop_flag.is_set():
                out = sh(["docker", "stats", "--no-stream", "--format",
                          "{{.Name}},{{.CPUPerc}},{{.MemUsage}}"],
                         check=False, capture=True).stdout
                t = time.time()
                for line in out.strip().splitlines():
                    if line.startswith("thg-"):
                        name, cpu, mem = line.split(",", 2)
                        f.write(f"{t:.1f},{name},{cpu.rstrip('%')},\"{mem}\"\n")
                f.flush()
                self.stop_flag.wait(1.0)

    def stop(self):
        self.stop_flag.set()
        self.join(timeout=10)


def run_was_clean(meta, out=None):
    """A run is valid only if it ran for its planned length without a pause.
    If the host slept (lid closed) or stalled, the run is either too long, too
    short (Locust died), or has a hole in the ~2 s docker-stats samples."""
    took = meta["finished"] - meta["started"]
    if meta.get("locust_rc") not in (0, 1):
        return False
    if not (meta["run_time_s"] - 5 <= took <= meta["run_time_s"] + 30):
        return False
    if out is not None:
        cpu = Path(out) / "cpu.csv"
        if not cpu.exists():
            return False
        ts = sorted({float(l.split(",", 1)[0]) for l in cpu.read_text().splitlines()[1:] if l})
        if len(ts) < 2 or max(b - a for a, b in zip(ts, ts[1:])) > 15:
            return False
    return True


def run_cell(name, config, load, level, rep, extra=None, arrival_s=ARRIVAL_S):
    """One experiment. `level` = human arrival rate as a multiple of capacity."""
    out = DATA / name
    meta_p = out / "meta.json"
    if meta_p.exists():
        if run_was_clean(json.loads(meta_p.read_text()), out):
            print(f"skip {name} (done)")
            return
        # e.g. the laptop slept mid-run: the timing is broken, so redo the cell.
        meta_p.rename(out / f"meta_interrupted_{int(time.time())}.json")
        print(f"redo {name} (previous attempt was interrupted)")
    if out.exists():  # never mix files from a failed/interrupted attempt into a new one
        for f in out.iterdir():
            if f.is_file() and not f.name.startswith("meta_"):
                f.unlink()
    out.mkdir(parents=True, exist_ok=True)
    extra = dict(extra or {})
    lp = dict(LOADS[load])
    lp.update({k: v for k, v in extra.items() if k in ("W_BUYER", "W_REFRESHER", "N_BOTS", "FARM_K", "SHARED_FRAC")})

    rate = level * CAPACITY                    # humans arriving per second
    n_humans = max(1, round(rate * arrival_s))
    n_fixed = lp.get("N_BOTS", 0) + (1 if lp.get("FARM_K", 0) else 0)
    run_time = int(arrival_s + PATIENCE_MAX_S + DRAIN_S)
    if config == "waitroom":  # queueing (<= PATIENCE_MAX_S) + admission session
        run_time += int(MODE_ENV["waitroom"]["WR_SESSION_S"])

    env = dict(os.environ)
    env.update({k: str(v) for k, v in MODE_ENV[config].items()})
    env.update({k: str(v) for k, v in extra.items() if k in ("RL_RATE", "RL_BURST", "WR_RATE")})
    env["MODE"] = config

    # Fresh stack for every run: no state carries over between cells.
    sh(["docker", "compose", "up", "-d", "--force-recreate", "--remove-orphans",
        "redis", "app", "waitroom", "nginx"], env=env, capture=True)
    wait_http("http://localhost:8080/healthz")
    sh(["docker", "compose", "exec", "-T", "redis", "redis-cli", "FLUSHALL"], capture=True)
    sh(["docker", "compose", "exec", "-T", "redis", "redis-cli", "SET", "inv", "1000000"], capture=True)
    time.sleep(1)

    classes = ["Buyer"] if lp.get("W_BUYER", 0) else []
    if lp.get("W_REFRESHER", 0):
        classes.append("Refresher")
    if lp.get("N_BOTS", 0):
        classes.append("Bot")
    if lp.get("FARM_K", 0):
        classes.append("FarmBot")

    rel = out.relative_to(ROOT / "data")
    locust_env = {
        "MODE": config, "PATIENCE_MIN_S": PATIENCE_MIN_S, "PATIENCE_MAX_S": PATIENCE_MAX_S, "WR_POLL_S": env.get("WR_POLL_S", 5),
        "WR_SESSION_S": env.get("WR_SESSION_S", 60),
        "OUT_DIR": f"/data/{rel}", **{k: v for k, v in lp.items()},
    }
    cmd = ["docker", "compose", "run", "--rm", "-T"]
    for k, v in locust_env.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += ["locust", "-f", "locustfile.py", *classes, "--headless",
            "-u", str(n_humans + n_fixed), "-r", f"{rate:.3f}",
            "--run-time", f"{run_time}s", "--stop-timeout", "0",
            "--processes", str(LOCUST_PROCS), "--csv", f"/data/{rel}/locust",
            "--only-summary", "--loglevel", "WARNING"]

    meta = {
        "name": name, "config": config, "load": load, "level": level, "rep": rep,
        "capacity_journeys_per_s": CAPACITY, "arrival_rate_per_s": rate,
        "n_humans": n_humans, "arrival_s": arrival_s, "patience_s": [PATIENCE_MIN_S, PATIENCE_MAX_S],
        "run_time_s": run_time, "classes": classes, "load_params": lp,
        "mode_env": {k: env[k] for k in MODE_ENV[config]}, "extra": extra,
        "started": time.time(),
    }
    mon = CpuMonitor(out / "cpu.csv")
    mon.start()
    print(f"run  {name}: {config}/{load} x{level} rep{rep} -> {n_humans} humans @ {rate:.1f}/s", flush=True)
    res = sh(cmd, env=env, check=False, capture=True, timeout=run_time + 180)
    mon.stop()
    meta["finished"] = time.time()
    meta["locust_rc"] = res.returncode
    (out / "locust_stdout.txt").write_text(res.stdout[-20000:] + "\n--- stderr ---\n" + res.stderr[-20000:])
    redis_stats = {}
    for key in ("sold", "wr:admitted", "wr:dropped", "wr:seq"):
        v = sh(["docker", "compose", "exec", "-T", "redis", "redis-cli", "GET", key],
               capture=True, check=False).stdout.strip()
        redis_stats[key] = int(v) if v.isdigit() else 0
    meta["redis"] = redis_stats
    # Only a clean run gets meta.json; anything else is retried on the next pass.
    ok = (res.returncode in (0, 1) and list(out.glob("journeys_*.csv"))
          and run_was_clean(meta, out))
    (out / ("meta.json" if ok else "meta_failed.json")).write_text(json.dumps(meta, indent=2))
    print(f"done {name}: rc={res.returncode} sold={redis_stats['sold']} "
          f"({meta['finished'] - meta['started']:.0f}s)", flush=True)


def grid_cells(grid):
    cells = []
    if grid in ("main", "pilot"):
        reps = range(1, REPS + 1) if grid == "main" else [1]
        levels = LEVELS if grid == "main" else [0.5, 1, 2, 4, 8]
        for rep in reps:  # rep is the outer loop so drift spreads over all cells
            block = [(c, l, x) for c in CONFIGS for l in LOADS if l in ("flash", "refresh", "bots") for x in levels]
            random.Random(rep).shuffle(block)
            for c, l, x in block:
                tag = "main" if grid == "main" else "pilot"
                cells.append((f"{tag}/{c}/{l}/x{x:g}/rep{rep}", c, l, x, rep, {}))
    elif grid == "special":
        for rep in range(1, REPS + 1):
            for c in CONFIGS:  # many buyers behind one address, at capacity
                cells.append((f"shared_ip/{c}/x1/rep{rep}", c, "flash", 1, rep, {"SHARED_FRAC": 0.10}))
            for k in (1, 5, 20):  # one bot farming K waiting-room sessions
                cells.append((f"farm/waitroom/K{k}/x4/rep{rep}", "waitroom", "flash", 4, rep, {"FARM_K": k}))
    elif grid == "sensitivity":
        for rep in range(1, REPS + 1):
            # NGINX rates must be integers, so 0.5 r/s is written as 30 r/m.
            for label, rl in (("0.5rps", "30r/m"), ("2rps", "2r/s"), ("5rps", "5r/s")):
                cells.append((f"sens/ratelimit/{label}/refresh/x2/rep{rep}",
                              "ratelimit", "refresh", 2, rep, {"RL_RATE": rl}))
            for frac in (0.5, 1.0):
                wr = round(frac * CAPACITY, 2)
                cells.append((f"sens/waitroom/adm{frac:g}C/flash/x4/rep{rep}",
                              "waitroom", "flash", 4, rep, {"WR_RATE": wr}))
    return cells


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", choices=["main", "pilot", "special", "sensitivity"])
    ap.add_argument("--one", nargs=3, metavar=("CONFIG", "LOAD", "LEVEL"))
    ap.add_argument("--name")
    ap.add_argument("--set", nargs="*", default=[], help="extra KEY=VALUE overrides")
    ap.add_argument("--arrival-s", type=float, default=ARRIVAL_S)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    extra = dict(kv.split("=", 1) for kv in a.set)
    if a.one:
        c, l, x = a.one
        name = a.name or f"adhoc/{c}/{l}/x{x}/{int(time.time())}"
        run_cell(name, c, l, float(x), 0, extra, arrival_s=a.arrival_s)
        return
    cells = grid_cells(a.grid)
    print(f"{len(cells)} cells")
    for cell in cells:
        if a.dry_run:
            print(cell[0])
            continue
        try:
            run_cell(*cell)
        except Exception as e:  # keep the grid going; the cell has no meta.json and will rerun
            print(f"FAILED {cell[0]}: {e}", flush=True)


if __name__ == "__main__":
    main()
