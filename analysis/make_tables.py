#!/usr/bin/env python3
"""Build the paper's LaTeX tables from data/summary/*.csv (run make_figures.py first).

Writes paper/tables/*.tex (booktabs) and prints the same numbers to stdout.
"""
from pathlib import Path

import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from load import summarize_all  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "data" / "summary"
TAB = ROOT / "paper" / "tables"
CFG = {"none": "No defense", "ratelimit": "Rate limit", "waitroom": "Waiting room"}
LOAD = {"flash": "Flash crowd", "refresh": "Refreshers", "bots": "Bots + buyers"}


def pct(x):
    return "--" if pd.isna(x) else f"{100 * x:.0f}\\%"


def sec(x):
    return "--" if pd.isna(x) else f"{x:.1f}"


def table_users(runs, level):
    """Table 1: fate of legitimate users at one offered load."""
    d = runs[runs["level"] == level]
    cols = ["frac_success", "frac_blocked", "frac_timed_out", "frac_error", "wait_median_s",
            "wait_max_s", "goodput_per_min", "p95_latency_s", "bot_share"]
    g = d.groupby(["load", "config"])[cols].mean()
    n = d.groupby(["load", "config"]).size()
    lines = [r"\begin{tabular}{llrrrrrrr}", r"\toprule",
             r"Load & Defense & Got ticket & Blocked & Timed out & Error & Median wait (s) & Max wait (s) & Bot share \\",
             r"\midrule"]
    for load in ("flash", "refresh", "bots"):
        for k, cfg in enumerate(("none", "ratelimit", "waitroom")):
            if (load, cfg) not in g.index:
                continue
            r = g.loc[(load, cfg)]
            lines.append(f"{LOAD[load] if k == 0 else ''} & {CFG[cfg]} & {pct(r.frac_success)} & "
                         f"{pct(r.frac_blocked)} & {pct(r.frac_timed_out)} & {pct(r.frac_error)} & "
                         f"{sec(r.wait_median_s)} & {sec(r.wait_max_s)} & "
                         f"{pct(r.bot_share) if load == 'bots' else '--'} \\\\")
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    out = "\n".join(lines)
    print(g.round(3).assign(n_runs=n).to_string())
    return out


def table_special(shared, farm):
    lines = [r"\begin{tabular}{lrrrr}", r"\toprule",
             r"Defense & \multicolumn{2}{c}{Got ticket} & \multicolumn{2}{c}{Blocked (429)} \\",
             r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}",
             r" & Own addr. & Shared addr. & Own addr. & Shared addr. \\", r"\midrule"]
    if len(shared):
        g = shared.groupby("config").mean(numeric_only=True)
        for cfg in ("none", "ratelimit", "waitroom"):
            if cfg in g.index:
                r = g.loc[cfg]
                lines.append(f"{CFG[cfg]} & {pct(r.succ_unique)} & {pct(r.succ_shared)} & "
                             f"{pct(r.blocked_unique)} & {pct(r.blocked_shared)} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    t1 = "\n".join(lines)
    lines = [r"\begin{tabular}{rrrrr}", r"\toprule",
             r"Sessions $K$ & Bot tickets & Buyer success & Bot median queue (s) & Buyer median queue (s) \\",
             r"\midrule"]
    if len(farm):
        g = farm.groupby("K").mean(numeric_only=True)
        for k, r in g.iterrows():
            lines.append(f"{k} & {r.bot_tickets:.1f} & {pct(r.buyer_success)} & "
                         f"{sec(r.bot_median_queue_s)} & {sec(r.buyer_median_queue_s)} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    if len(shared):
        print(shared.groupby("config").mean(numeric_only=True).round(3).to_string())
    if len(farm):
        print(farm.groupby("K").mean(numeric_only=True).round(3).to_string())
    return t1, "\n".join(lines)


def sensitivity_runs(runs):
    """Sensitivity runs plus the matching main-grid baseline cells."""
    sens = summarize_all("sens/*/*/*/*/*")
    if len(sens):
        sens["setting"] = [n.split("/")[2] for n in sens["name"]]
    base_rl = runs[(runs.config == "ratelimit") & (runs.load == "refresh") & (runs.level == 2)].assign(setting="1rps")
    base_wr = runs[(runs.config == "waitroom") & (runs.load == "flash") & (runs.level == 4)].assign(setting="adm0.75C")
    df = pd.concat([sens, base_rl, base_wr], ignore_index=True)
    df.to_csv(SUMMARY / "sensitivity.csv", index=False)
    return df


def table_sensitivity(df):
    """Table 4: how much the defense's one knob matters."""
    rows = [("ratelimit", "0.5rps", "0.5 req/s"), ("ratelimit", "1rps", "1 req/s (main)"),
            ("ratelimit", "2rps", "2 req/s"), ("ratelimit", "5rps", "5 req/s"),
            ("waitroom", "adm0.5C", r"$0.5\,C$"), ("waitroom", "adm0.75C", r"$0.75\,C$ (main)"),
            ("waitroom", "adm1C", r"$1.0\,C$")]
    cols = ["goodput_per_min", "frac_success", "frac_blocked", "frac_error", "p95_latency_s", "wait_median_s"]
    g = df.groupby(["config", "setting"])[cols].mean()
    lines = [r"\begin{tabular}{llrrrrrr}", r"\toprule",
             r"Defense & Setting & Res./min & Got ticket & Blocked & Error & p95 (s) & Median wait (s) \\",
             r"\midrule"]
    last = None
    for cfg, key, label in rows:
        if (cfg, key) not in g.index:
            continue
        if last and cfg != last:
            lines.append(r"\midrule")
        r = g.loc[(cfg, key)]
        first = cfg != last
        lines.append(f"{CFG[cfg] if first else ''} & {label} & {r.goodput_per_min:.0f} & {pct(r.frac_success)} & "
                     f"{pct(r.frac_blocked)} & {pct(r.frac_error)} & {sec(r.p95_latency_s)} & {sec(r.wait_median_s)} \\\\")
        last = cfg
    lines += [r"\bottomrule", r"\end{tabular}"]
    print(g.round(3).to_string())
    return "\n".join(lines)


def main():
    TAB.mkdir(parents=True, exist_ok=True)
    runs = pd.read_csv(SUMMARY / "runs.csv")
    lvl = 4 if 4 in set(runs["level"]) else runs["level"].max()
    (TAB / "tab1_users.tex").write_text(table_users(runs, lvl))
    shared = pd.read_csv(SUMMARY / "shared_ip.csv") if (SUMMARY / "shared_ip.csv").stat().st_size > 1 else pd.DataFrame()
    farm = pd.read_csv(SUMMARY / "farm.csv") if (SUMMARY / "farm.csv").stat().st_size > 1 else pd.DataFrame()
    t2, t3 = table_special(shared, farm)
    (TAB / "tab2_shared_ip.tex").write_text(t2)
    (TAB / "tab3_farm.tex").write_text(t3)
    (TAB / "tab4_sensitivity.tex").write_text(table_sensitivity(sensitivity_runs(runs)))
    # Full per-cell numbers for the appendix / README.
    cols = ["goodput_per_min", "p95_latency_s", "frac_success", "frac_blocked", "frac_timed_out",
            "frac_error", "wait_median_s", "wait_max_s", "bot_share", "cpu_app", "cpu_locust"]
    full = runs.groupby(["load", "config", "level"])[cols].agg(["mean", "min", "max"])
    full.round(3).to_csv(SUMMARY / "cells.csv")
    print("wrote paper/tables/*.tex and data/summary/cells.csv")


if __name__ == "__main__":
    main()
