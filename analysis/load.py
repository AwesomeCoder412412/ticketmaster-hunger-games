"""Load raw run directories and compute the per-run metrics used in the paper.

Definitions (also stated in the paper's Method section):
  t = 0              first human arrival in the run
  steady window      [WIN_START, WIN_END) seconds, inside the arrival window
  goodput            legitimate (buyer/refresher) reservations completed in the
                     steady window, per minute
  p95 latency        95th percentile response time of legitimate page requests
                     (home, event, reserve) issued in the steady window; failed
                     requests count at the time they failed, timeouts at the
                     client timeout. Waiting-room queue time is NOT included
                     (it is reported separately as wait).
  outcome shares     over all humans who arrived: success / blocked (gave up
                     after the rate limiter's 429s) / timed out (gave up waiting,
                     in the queue or on unanswered requests) / error (5xx)
  wait               arrival -> successful reservation, successful humans only
  contested period   t = 0 until the last human finished or gave up. Bots keep
                     running after the crowd has gone; with unlimited inventory
                     their purchases then take nothing from anyone, so bot
                     metrics only count what happened in the contested period.
  bot share          fraction of reservations completed in the contested period
                     that were made by bots
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
WIN_START, WIN_END = 30.0, 90.0
LEGIT = {"buyer", "refresher"}
PAGES = {"home", "event", "reserve"}


def read_many(d, prefix):
    files = sorted(d.glob(f"{prefix}_*.csv"))
    frames = [pd.read_csv(f) for f in files if f.stat().st_size > 0]
    frames = [f for f in frames if len(f)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def load_run(d):
    d = Path(d)
    meta = json.loads((d / "meta.json").read_text())
    jr = read_many(d, "journeys")
    rq = read_many(d, "requests")
    cpu = pd.read_csv(d / "cpu.csv") if (d / "cpu.csv").exists() else pd.DataFrame()
    t0 = jr["arrive_t"].min() if len(jr) else rq["t"].min()
    if len(jr):
        for c in ("arrive_t", "admit_t", "done_t"):
            jr[c] = jr[c] - t0
    if len(rq):
        rq["t"] = rq["t"] - t0
        rq["t_done"] = rq["t"] + rq["latency_s"]
    if len(cpu):
        cpu["t"] = cpu["t"] - t0
    return meta, jr, rq, cpu


def contested_end(jr):
    """Time the last human finished or gave up (relative to t = 0)."""
    return float(jr["done_t"].max()) if len(jr) else np.nan


def summarize(d):
    meta, jr, rq, cpu = load_run(d)
    s = {k: meta[k] for k in ("name", "config", "load", "level", "rep")}
    s["n_humans_logged"] = len(jr)
    s["n_humans_expected"] = meta["n_humans"]

    legit_rq = rq[rq["cls"].isin(LEGIT)] if len(rq) else rq
    res_ok = legit_rq[(legit_rq["name"] == "reserve") & (legit_rq["status"] == 200)]
    in_win = res_ok[(res_ok["t_done"] >= WIN_START) & (res_ok["t_done"] < WIN_END)]
    s["goodput_per_min"] = len(in_win) * 60.0 / (WIN_END - WIN_START)

    pages = legit_rq[legit_rq["name"].isin(PAGES)]
    pw = pages[(pages["t"] >= WIN_START) & (pages["t"] < WIN_END)]
    s["p95_latency_s"] = float(np.percentile(pw["latency_s"], 95)) if len(pw) else np.nan
    s["p50_latency_s"] = float(np.percentile(pw["latency_s"], 50)) if len(pw) else np.nan
    s["frac_req_failed"] = float((pw["status"] != 200).mean()) if len(pw) else np.nan

    for oc in ("success", "blocked", "timed_out", "error"):
        s[f"frac_{oc}"] = float((jr["outcome"] == oc).mean()) if len(jr) else np.nan
    ok = jr[jr["outcome"] == "success"]
    wait = ok["done_t"] - ok["arrive_t"]
    s["wait_median_s"] = float(wait.median()) if len(ok) else np.nan
    s["wait_max_s"] = float(wait.max()) if len(ok) else np.nan
    s["n_success"] = int(len(ok))

    s["contested_end_s"] = contested_end(jr)
    all_ok = rq[(rq["name"] == "reserve") & (rq["status"] == 200)] if len(rq) else rq
    s["bot_share_whole_run"] = (all_ok["cls"].str.startswith(("bot", "farm")).mean()
                                if len(all_ok) else np.nan)
    all_ok = all_ok[all_ok["t_done"] < s["contested_end_s"]] if len(all_ok) else all_ok
    bots_ok = all_ok[all_ok["cls"].str.startswith(("bot", "farm"))] if len(all_ok) else all_ok
    s["reservations_total"] = int(len(all_ok))
    s["reservations_bots"] = int(len(bots_ok))
    s["bot_share"] = len(bots_ok) / len(all_ok) if len(all_ok) else np.nan
    for c in ("bot_naive", "bot_rotating", "farmbot"):
        s[f"res_{c}"] = int((bots_ok["cls"] == c).sum()) if len(bots_ok) else 0

    if len(cpu):
        cw = cpu[(cpu["t"] >= WIN_START) & (cpu["t"] < WIN_END)]
        for name, col in (("app", "cpu_app"), ("locust", "cpu_locust"), ("nginx", "cpu_nginx"),
                          ("waitroom", "cpu_waitroom")):
            sel = cw[cw["container"].str.contains(name)]
            s[col] = float(sel["cpu_pct"].mean()) if len(sel) else np.nan
    s["redis_sold"] = meta.get("redis", {}).get("sold")
    return s


def summarize_all(pattern):
    rows = []
    for m in sorted(RAW.glob(f"{pattern}/meta.json")):
        try:
            rows.append(summarize(m.parent))
        except Exception as e:  # surface, don't hide, broken runs
            print(f"WARNING: could not summarize {m.parent}: {e}")
    return pd.DataFrame(rows)


if __name__ == "__main__":
    import sys
    pd.set_option("display.width", 250, "display.max_columns", 40)
    df = summarize_all(sys.argv[1] if len(sys.argv) > 1 else "**")
    print(df.T if len(df) < 4 else df)
