"""All experiment parameters in one place (cited by the paper's Method section)."""

# Server capacity in buyer journeys per second, measured by
# experiments/calibrate.py with no defense (see data/raw/calibration/).
CAPACITY = 9.9

ARRIVAL_S = 90      # humans arrive over this window
PATIENCE_MIN_S = 30  # each human's patience ~ Uniform[30, 90] s (mean 60)
PATIENCE_MAX_S = 90
DRAIN_S = 15        # extra time so the last arrivals can finish
REPS = 3
LOCUST_PROCS = 4

CONFIGS = ["none", "ratelimit", "waitroom"]
LEVELS = [0.5, 1, 2, 4, 8]  # human arrival rate / CAPACITY

# Defense settings.
MODE_ENV = {
    "none": {},
    # 1 request/s per client address with a burst of 5 (ngx_http_limit_req_module).
    "ratelimit": {"RL_RATE": "1r/s", "RL_BURST": 5},
    # Admit 75% of capacity, following Cloudflare's guidance to set total active
    # users to 75% of origin capacity. Queued users poll every 5 s.
    "waitroom": {"WR_RATE": round(0.75 * CAPACITY, 2), "WR_POLL_S": 5, "WR_SESSION_S": 60},
}

# Traffic mixes (see loadgen/locustfile.py for the user models).
LOADS = {
    "flash":   {"W_BUYER": 1, "W_REFRESHER": 0, "N_BOTS": 0},
    "refresh": {"W_BUYER": 1, "W_REFRESHER": 1, "N_BOTS": 0},
    # 10 scalper bots (5 single-address, 5 rotating over 50 addresses), each
    # attempting a purchase about once a second -- about one server's worth of
    # demand on top of the human crowd.
    "bots":    {"W_BUYER": 1, "W_REFRESHER": 0, "N_BOTS": 10, "BOT_PAUSE_S": 1.0, "BOT_IP_POOL": 50},
}
