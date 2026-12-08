#!/usr/bin/env python3
"""Rebuild every figure in the paper from data/raw/ (no Docker needed).

  .venv/bin/python analysis/make_figures.py

Writes PDFs (for LaTeX) and PNGs (for slides/README) to paper/figures/, and the
per-run metric table to data/summary/runs.csv.
"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
from load import ROOT, summarize_all  # noqa: E402
from params import CAPACITY, MODE_ENV  # noqa: E402

FIG = ROOT / "paper" / "figures"
SUMMARY = ROOT / "data" / "summary"

# Categorical slots 1-3 of the validated reference palette (all-pairs safe),
# plus marker and dash so identity never depends on color alone.
STYLE = {
    "none":      dict(color="#257de0", marker="o", ls="-",  label="No defense"),
    "ratelimit": dict(color="#f47230", marker="s", ls="--", label="Rate limit"),
    "waitroom":  dict(color="#00b894", marker="^", ls=":",  label="Waiting room"),
}
LOAD_TITLE = {"flash": "Flash crowd (buyers)", "refresh": "Buyers + refreshers", "bots": "Buyers + bots"}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.family": "serif", "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
    "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2, "ytick.color": TEXT2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "lines.linewidth": 1.4, "lines.markersize": 4,
    "pdf.fonttype": 42, "savefig.bbox": "tight", "savefig.dpi": 200,
})


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{name}.pdf")
    fig.savefig(FIG / f"{name}.png")
    plt.close(fig)
    print(f"wrote paper/figures/{name}.pdf/.png")


def agg(df, by, col):
    g = df.groupby(by)[col]
    return g.mean(), g.min(), g.max()


def fig_main(main):
    """Fig. 1: goodput and p95 latency vs offered load, one line per defense."""
    loads = [l for l in ("flash", "refresh", "bots") if l in set(main["load"])]
    fig, axes = plt.subplots(2, len(loads), figsize=(7.0, 3.6), sharex=True, squeeze=False)
    for j, load in enumerate(loads):
        d = main[main["load"] == load]
        for row, (col, ylabel) in enumerate((("goodput_per_min", "Legit reservations / min"),
                                             ("p95_latency_s", "p95 page latency (s)"))):
            ax = axes[row][j]
            for cfg, st in STYLE.items():
                dd = d[d["config"] == cfg]
                if dd.empty:
                    continue
                m, lo, hi = agg(dd, "level", col)
                ax.fill_between(m.index, lo, hi, color=st["color"], alpha=0.15, lw=0)
                ax.plot(m.index, m.values, color=st["color"], marker=st["marker"], ls=st["ls"],
                        label=st["label"], markeredgecolor="white", markeredgewidth=0.5)
            if row == 0:
                ax.axhline(CAPACITY * 60, color=TEXT2, lw=0.8, ls=(0, (1, 2)))
                ax.text(0.5, CAPACITY * 60, " server capacity", color=TEXT2, fontsize=6.5,
                        va="bottom", ha="left")
                wr = MODE_ENV["waitroom"]["WR_RATE"] * 60
                ax.axhline(wr, color=STYLE["waitroom"]["color"], lw=0.6, ls=(0, (1, 2)), alpha=0.8)
                ax.text(8.6, wr, "admission\nrate", color=TEXT2, fontsize=5.5, va="center", ha="left")
                ax.set_title(LOAD_TITLE[load], color=TEXT)
                ax.set_ylim(bottom=0)
            else:
                ax.set_yscale("log")
                ax.set_ylim(0.1, 20)
                ax.axhline(10, color=TEXT2, lw=0.6, ls=(0, (1, 2)))  # client timeout caps p95
                ax.text(0.5, 10, " 10 s client timeout", color=TEXT2, fontsize=5.5, va="bottom", ha="left")
            ax.set_xscale("log", base=2)
            ax.set_xticks([0.5, 1, 2, 4, 8], ["0.5×", "1×", "2×", "4×", "8×"])
            if j == 0:
                ax.set_ylabel(ylabel)
    h, lab = axes[0][0].get_legend_handles_labels()
    fig.legend(h, lab, loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 1.04))
    fig.supxlabel("Offered load (human arrival rate / server capacity)", fontsize=8, y=0.02)
    fig.tight_layout()
    save(fig, "fig1_goodput_latency")


def fig_outcomes(main):
    """Fig. 2: what happened to every legitimate user, at each load level."""
    loads = [l for l in ("flash", "refresh", "bots") if l in set(main["load"])]
    cats = [("frac_success", "Got a ticket", "#191919"), ("frac_blocked", "Blocked (429)", "#f47230"),
            ("frac_timed_out", "Timed out / gave up", "#9c9c9c"), ("frac_error", "Server error", "#ec4647")]
    fig, axes = plt.subplots(len(loads), 3, figsize=(7.0, 1.35 * len(loads) + 0.5),
                             sharex=True, sharey=True, squeeze=False)
    for i, load in enumerate(loads):
        for j, cfg in enumerate(STYLE):
            ax = axes[i][j]
            d = main[(main["load"] == load) & (main["config"] == cfg)]
            if d.empty:
                ax.set_visible(False)
                continue
            m = d.groupby("level")[[c for c, _, _ in cats]].mean()
            x = np.arange(len(m))
            bottom = np.zeros(len(m))
            for c, lab, colr in cats:
                ax.bar(x, m[c].values, bottom=bottom, color=colr, width=0.7, label=lab,
                       edgecolor="white", linewidth=0.8)
                bottom += m[c].values
            ax.set_xticks(x, [f"{v:g}×" for v in m.index])
            ax.set_ylim(0, 1)
            ax.grid(axis="x", visible=False)
            if i == 0:
                ax.set_title(STYLE[cfg]["label"], color=TEXT)
            if j == 0:
                ax.set_ylabel(LOAD_TITLE[load].replace(" (buyers)", ""), fontsize=7)
            if i == len(loads) - 1:
                ax.set_xlabel("Offered load")
    h, lab = axes[0][0].get_legend_handles_labels()
    fig.legend(h, lab, loc="upper center", ncol=4, frameon=False, bbox_to_anchor=(0.5, 1.05))
    fig.tight_layout()
    save(fig, "fig2_outcomes")


def fig_special(shared, farm):
    """Fig. 3: (a) buyers behind one shared address, (b) session-farming bot."""
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.2))
    ax = axes[0]
    if len(shared):
        cfgs = [c for c in STYLE if c in set(shared["config"])]
        x = np.arange(len(cfgs))
        for k, (col, lab, alpha) in enumerate((("succ_unique", "Own address", 1.0),
                                                ("succ_shared", "Shared address (10%)", 0.45))):
            m = shared.groupby("config")[col].mean().reindex(cfgs)
            lo = shared.groupby("config")[col].min().reindex(cfgs)
            hi = shared.groupby("config")[col].max().reindex(cfgs)
            bars = ax.bar(x + (k - 0.5) * 0.36, m.values, 0.34,
                          color=[STYLE[c]["color"] for c in cfgs], alpha=alpha, label=lab,
                          edgecolor="white", linewidth=0.8,
                          yerr=[m.values - lo.values, hi.values - m.values], ecolor=TEXT2, capsize=2,
                          error_kw={"lw": 0.7})
            for b, v in zip(bars, m.values):
                ax.text(b.get_x() + b.get_width() / 2, v + 0.04, f"{v:.0%}", ha="center", fontsize=6.5, color=TEXT)
        ax.set_xticks(x, [STYLE[c]["label"] for c in cfgs])
        ax.set_ylim(0, 1.32)
        ax.set_yticks(np.arange(0, 1.01, 0.2))
        ax.set_ylabel("Buyers who got a ticket")
        ax.set_title("(a) Buyers behind one address, load = 1×", color=TEXT)
        ax.legend(frameon=False, loc="upper center", ncol=2, fontsize=6.5)
        ax.grid(axis="x", visible=False)
    ax = axes[1]
    if len(farm):
        m = farm.groupby("K")[["bot_tickets", "buyer_tickets_per_buyer_x_K"]].mean()
        lo = farm.groupby("K")["bot_tickets"].min()
        hi = farm.groupby("K")["bot_tickets"].max()
        ax.errorbar(m.index, m["bot_tickets"], yerr=[m["bot_tickets"] - lo, hi - m["bot_tickets"]],
                    color=STYLE["waitroom"]["color"], marker="^", ls="-", capsize=2,
                    label="Farming bot (K sessions)")
        ax.plot(m.index, m["buyer_tickets_per_buyer_x_K"], color=TEXT2, marker="o", ls="--",
                label="K honest buyers (expected)")
        ax.set_xscale("log")
        ax.set_xticks([1, 5, 20], ["1", "5", "20"])
        ax.minorticks_off()
        ax.set_xlabel("Waiting-room sessions held by one bot (K)")
        ax.set_ylabel("Tickets while humans\nwere still trying")
        ax.set_title("(b) One bot holding K queue sessions, load = 4×", color=TEXT)
        ax.legend(frameon=False, fontsize=6.5)
    fig.tight_layout()
    save(fig, "fig3_special_cases")


def shared_ip_table():
    from load import RAW, load_run
    rows = []
    for m in sorted(RAW.glob("shared_ip/*/*/*/meta.json")):
        meta, jr, _, _ = load_run(m.parent)
        rows.append({"config": meta["config"], "rep": meta["rep"],
                     "n_shared": int(jr["shared"].sum()), "n_unique": int((jr["shared"] == 0).sum()),
                     "succ_shared": (jr[jr["shared"] == 1]["outcome"] == "success").mean(),
                     "succ_unique": (jr[jr["shared"] == 0]["outcome"] == "success").mean(),
                     "blocked_shared": (jr[jr["shared"] == 1]["outcome"] == "blocked").mean(),
                     "blocked_unique": (jr[jr["shared"] == 0]["outcome"] == "blocked").mean()})
    return pd.DataFrame(rows)


def farm_table():
    from load import RAW, contested_end, load_run
    rows = []
    for m in sorted(RAW.glob("farm/waitroom/*/*/*/meta.json")):
        meta, jr, rq, _ = load_run(m.parent)
        k = meta["load_params"]["FARM_K"]
        end = contested_end(jr)
        ok = rq[(rq["name"] == "reserve") & (rq["status"] == 200)]
        bot = int(((ok["cls"] == "farmbot") & (ok["t_done"] < end)).sum())
        bot_all = int((ok["cls"] == "farmbot").sum())
        n_buy = len(jr)
        buyer_ok = int((jr["outcome"] == "success").sum())
        # queue time of bot sessions that joined while humans were still arriving
        adm = rq[(rq["cls"] == "farmbot") & (rq["name"] == "bot_admitted") & (rq["t"] < meta["arrival_s"])]
        rows.append({"K": k, "rep": meta["rep"], "bot_tickets": bot, "bot_tickets_whole_run": bot_all,
                     "n_buyers": n_buy,
                     "buyer_success": buyer_ok / n_buy if n_buy else np.nan,
                     "buyer_tickets_per_buyer_x_K": k * buyer_ok / n_buy if n_buy else np.nan,
                     "bot_median_queue_s": float(adm["latency_s"].median()) if len(adm) else np.nan,
                     "buyer_median_queue_s": float((jr["admit_t"] - jr["arrive_t"]).median())})
    return pd.DataFrame(rows)


def main():
    SUMMARY.mkdir(parents=True, exist_ok=True)
    main_df = summarize_all("main/*/*/*/*")
    if main_df.empty:  # fall back to pilot data so the script is usable early
        main_df = summarize_all("pilot/*/*/*")
    main_df.to_csv(SUMMARY / "runs.csv", index=False)
    print(f"{len(main_df)} main-grid runs")
    if len(main_df):
        fig_main(main_df)
        fig_outcomes(main_df)
    sh, fa = shared_ip_table(), farm_table()
    sh.to_csv(SUMMARY / "shared_ip.csv", index=False)
    fa.to_csv(SUMMARY / "farm.csv", index=False)
    if len(sh) or len(fa):
        fig_special(sh, fa)


if __name__ == "__main__":
    main()
