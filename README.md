# Ticketmaster Hunger Games: testbed, data, and analysis

Code and data for the Method and Results sections of *Ticketmaster Hunger Games* (Harris, Segil, Sharma; University of Chicago, Internet Censorship, Autumn 2026).

**Paper:** [final paper (PDF)](https://github.com/AwesomeCoder412412/internet-censorship/blob/main/Ticketmaster_Hunger_Games_Final_Paper.pdf) · **Video:** https://youtu.be/mOBDJRlPNAg

**Question:** when a ticket site is overwhelmed by a flash crowd, refreshers, or bots, what do rate limiting and a virtual waiting room each cost legitimate buyers? We build a small ticket site whose capacity is limited on purpose (the origin is pinned to one CPU core). We put each defense in front of it, overload it with Locust, and record what happened to every simulated person.

```
Locust (4 procs) ──X-Client-IP──▶ NGINX ──/api/*──▶ FastAPI origin (1 core) ──▶ Redis
                                    └──/queue/*──▶ waiting room + admitter ──┘
```

## Reproduce the paper's figures and tables (no Docker, about a minute)

The raw data for every run is included in `data/raw/` (about 190 MB of CSV).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-analysis.txt
make figures
```

`make figures` just runs the two scripts below. If `make` is unavailable (on macOS it needs the Xcode command-line tools), run them directly:

```bash
.venv/bin/python analysis/make_figures.py
.venv/bin/python analysis/make_tables.py
```

| Paper item | File | Made by |
|---|---|---|
| Fig. 1: goodput and p95 latency vs. offered load | `paper/figures/fig1_goodput_latency.pdf` | `analysis/make_figures.py::fig_main` |
| Fig. 2: outcome of every legitimate user | `paper/figures/fig2_outcomes.pdf` | `analysis/make_figures.py::fig_outcomes` |
| Fig. 3: shared address and session farming | `paper/figures/fig3_special_cases.pdf` | `analysis/make_figures.py::fig_special` |
| Table 1: fate of legitimate users at 4× load | `paper/tables/tab1_users.tex` | `analysis/make_tables.py::table_users` |
| Tables 2–3: special cases | `paper/tables/tab2_shared_ip.tex`, `tab3_farm.tex` | `analysis/make_tables.py::table_special` |
| Table 4: sensitivity to each defense's setting | `paper/tables/tab4_sensitivity.tex` | `analysis/make_tables.py::table_sensitivity` |
| Every main-grid number, per cell (mean/min/max) | `data/summary/cells.csv` | `analysis/make_tables.py` |
| Per-run metrics | `data/summary/runs.csv`, `shared_ip.csv`, `farm.csv`, `sensitivity.csv` | `analysis/make_figures.py`, `make_tables.py` |

Metric definitions are in the docstring of `analysis/load.py` and in the paper's Metrics subsection. Bot metrics count only the *contested period* (until the last human finished or gave up), because bots keep buying after the crowd has gone and inventory is unlimited.

## Re-run the experiments (Docker, ~11 hours)

Requirements:
- Docker with Compose v2, in a Linux VM with **at least 8 CPUs**. The core layout is pinned in `docker-compose.yml`: origin on core 0, Redis 1, NGINX 2, waiting room 3, Locust 4–7. On macOS we used `colima start --cpu 8 --memory 12 --vm-type vz`.
- Python 3.10+ on the host to drive the runs.

```bash
make setup          # venv + build images
make test           # 4 integration tests against the live stack (~30 s)
make calibrate      # measure origin capacity (we got 9.9 purchases/s; set CAPACITY in experiments/params.py)
make pilot          # 45 runs, 1 repetition (~2.5 h), optional
make experiments    # main grid (135) + special cases (18) + sensitivity (15) runs
make figures
```

A run only gets a `meta.json` if it lasted its planned length with no gap in the ~2 s CPU samples. A run cut short or stretched by host sleep gets `meta_failed.json` instead and is redone on the next pass. Some run directories keep a `meta_failed.json` from a discarded attempt next to the valid `meta.json`. The runner skips runs that already have a valid `meta.json`, so an interrupted grid resumes where it stopped.

On a laptop, run the grid in the background and pause it before closing the lid:

```bash
experiments/grid_resume.sh    # start or resume, detached; progress in data/grid_log.txt
experiments/grid_pause.sh     # stop now; the run in progress is discarded and redone later
```

To run a single cell:

```bash
.venv/bin/python experiments/run.py --one waitroom bots 4
```

## Layout

```
app/            FastAPI origin (main.py), waiting room (waitroom.py), admitter (admitter.py)
nginx/          nginx.conf + one template directory per defense (none / ratelimit / waitroom)
loadgen/        locustfile.py: Buyer, Refresher, Bot, FarmBot (+ Saturator for calibration)
experiments/    params.py (every parameter), run.py (grid runner), calibrate.py, grid_pause.sh / grid_resume.sh
analysis/       load.py (metrics), make_figures.py, make_tables.py
tests/          integration tests against the running stack
data/raw/       one directory per run (main/, shared_ip/, farm/, sens/, pilots, calibration): requests_*.csv, journeys_*.csv, cpu.csv, meta.json, Locust stats
data/summary/   derived per-run and per-cell tables
paper/          method.tex, results.tex, sections.bib, figures/, tables/, main.tex (standalone preview)
notes/          verification log, reflection log, AI-usage draft
```

### Raw data format

- `requests_<pid>.csv`: one row per HTTP request.
  - Columns: `t` (epoch s), `uid`, `cls` (buyer / refresher / bot_naive / bot_rotating / farmbot), `name` (home / event / reserve / queue_join / bot_admitted), `status` (0 = client timeout or connection error), `latency_s`.
  - Waiting-room status polls are counted per user, not logged one by one.
- `journeys_<pid>.csv`: one row per simulated human.
  - Columns: arrival, admission and finish times; `outcome` (success / blocked / timed_out / error); the last error; and request counters.
- `cpu.csv`: `docker stats` samples about every 2 s for each container.
- `meta.json`: every parameter of the run, Redis counters at the end, and timestamps.

## Ethics

Everything runs locally against our own server. No real website is contacted and no real user data exists. The synthetic client addresses are drawn from private (10.0.0.0/8) and shared (100.64.0.0/10) address space.

## License

MIT (see `LICENSE`).
