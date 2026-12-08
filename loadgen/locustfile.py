"""Traffic models for the ticket testbed.

Arrivals are open-loop: each human Locust user is ONE simulated person who
arrives once (Locust spawns them at a fixed rate = the offered load), makes a
single attempt to buy a ticket, logs the outcome, and then idles. Patience:
each human draws a patience uniformly from [PATIENCE_MIN_S, PATIENCE_MAX_S]
and stops sending requests that long after arriving; behind the waiting room,
patience bounds the time spent queueing, and an admitted visitor then has the
admission session (WR_SESSION_S) to finish buying.
Bots run for the whole test.

User types
  Buyer      home -> event page -> reserve, 1-3 s think time, retries a failed
             step after ~2 s, 10 s per-request timeout.
  Refresher  same journey, but reloads the event page 3 extra times, retries
             after ~0.5 s, gives up on a hanging request after 5 s, and polls
             the waiting room every 1 s instead of every WR_POLL_S.
  Bot        loops event page -> reserve with no think time, pausing BOT_PAUSE_S
             between attempts. Half the bots use one fixed address ("naive"),
             half rotate over BOT_IP_POOL addresses ("rotating" / proxies).
  FarmBot    one scalper holding FARM_K simultaneous waiting-room sessions,
             each on its own address (special case).

Every request carries X-Client-IP, a synthetic client address that NGINX uses
as the client's IP. SHARED_FRAC of humans sit behind one shared address
(special case: carrier-grade NAT / campus network).

Outputs (per Locust process, in OUT_DIR):
  requests_<pid>.csv   one row per request (queue polls are only counted)
  journeys_<pid>.csv   one row per human: arrival, admission, outcome
"""
import atexit
import csv
import itertools
import os
import random
import time

import gevent
from locust import FastHttpUser, constant, events, task

E = os.environ
MODE = E.get("MODE", "none")
PATIENCE_MIN = float(E.get("PATIENCE_MIN_S", "30"))
PATIENCE_MAX = float(E.get("PATIENCE_MAX_S", "90"))
POLL = float(E.get("WR_POLL_S", "5"))
SESSION = float(E.get("WR_SESSION_S", "60"))
W_BUYER = int(E.get("W_BUYER", "1"))
W_REFRESHER = int(E.get("W_REFRESHER", "0"))
N_BOTS = int(E.get("N_BOTS", "0"))
BOT_PAUSE = float(E.get("BOT_PAUSE_S", "1.0"))
BOT_POLL = float(E.get("BOT_POLL_S", "0.5"))
BOT_IP_POOL = int(E.get("BOT_IP_POOL", "50"))
FARM_K = int(E.get("FARM_K", "0"))
SHARED_FRAC = float(E.get("SHARED_FRAC", "0"))
SHARED_IP = "100.64.0.1"  # RFC 6598 shared address space (CGNAT)
OUT = E.get("OUT_DIR", "/data/tmp")

_pid = os.getpid()
_ids = itertools.count()
_files = {}
_writers = {}

REQ_COLS = ["t", "uid", "cls", "name", "status", "latency_s"]
JOUR_COLS = ["uid", "cls", "ip", "shared", "patience_s", "arrive_t", "admit_t", "done_t",
             "outcome", "last_err", "n_req", "n_429", "n_403", "n_5xx",
             "n_timeout", "n_polls", "n_rejoin"]


def writer(kind, cols):
    # Opened lazily so each forked Locust worker process writes its own file.
    if kind not in _writers:
        os.makedirs(OUT, exist_ok=True)
        f = open(os.path.join(OUT, f"{kind}_{os.getpid()}.csv"), "w", newline="")
        w = csv.writer(f)
        w.writerow(cols)
        _files[kind], _writers[kind] = f, w
    return _writers[kind]


def flush_all(**_):
    for f in _files.values():
        f.flush()


atexit.register(flush_all)
events.test_stop.add_listener(flush_all)
events.quitting.add_listener(flush_all)


def rand_ip():
    return f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"


class Client(FastHttpUser):
    abstract = True
    host = "http://nginx"
    wait_time = constant(0)
    network_timeout = 10.0
    connection_timeout = 5.0
    cls = "client"

    def new_uid(self):
        return f"{os.getpid()}-{next(_ids)}"

    def ip_for_request(self):
        return self.ip

    def req(self, method, path, name, token=None, log=True):
        """Issue one request; return (status, json-or-None). status 0 = timeout/conn error."""
        headers = {"X-Client-IP": self.ip_for_request()}
        if token:
            headers["X-WR-Token"] = token
        t0 = time.time()
        body = None
        with self.client.request(method, path, name=name, headers=headers,
                                 catch_response=True) as resp:
            st = resp.status_code or 0
            if 200 <= st < 300:
                resp.success()
                try:
                    body = resp.json()
                except Exception:
                    body = None
            else:
                resp.failure(f"status {st}")
        if log:
            writer("requests", REQ_COLS).writerow(
                [f"{t0:.3f}", self.uid, self.cls, name, st, f"{time.time() - t0:.4f}"])
        return st, body


class Human(Client):
    abstract = True
    think = (1.0, 3.0)
    backoff = 2.0
    poll = POLL
    extra_refreshes = 0

    def on_start(self):
        self.uid = self.new_uid()
        self.shared = random.random() < SHARED_FRAC
        self.ip = SHARED_IP if self.shared else rand_ip()
        self.arrive = time.time()
        self.patience = random.uniform(PATIENCE_MIN, PATIENCE_MAX)
        self.deadline = self.arrive + self.patience
        self.token = None
        self.admit_t = None
        self.c = dict(n_req=0, n_429=0, n_403=0, n_5xx=0, n_timeout=0, n_polls=0, n_rejoin=0)
        self.last_err = ""

    def note(self, st):
        self.c["n_req"] += 1
        if st == 0:
            self.c["n_timeout"] += 1
            self.last_err = "timeout"
        elif st == 429:
            self.c["n_429"] += 1
            self.last_err = "blocked"
        elif st == 403:
            self.c["n_403"] += 1
            self.last_err = "not_admitted"
        elif st >= 500:
            self.c["n_5xx"] += 1
            self.last_err = "5xx"

    def time_left(self):
        return self.deadline - time.time()

    def nap(self, s):
        gevent.sleep(max(0.0, min(s, self.time_left())))

    def enter_queue(self):
        """Join the waiting room and poll until admitted. True if admitted in time."""
        while self.time_left() > 0:
            st, body = self.req("POST", "/queue/join", "queue_join")
            self.note(st)
            if st != 200 or not body:
                self.nap(self.backoff * random.uniform(0.75, 1.25))
                continue
            self.token = body["token"]
            while self.time_left() > 0:
                self.nap(self.poll)
                if self.time_left() <= 0:
                    break
                st, body = self.req("GET", "/queue/status", "queue_status", self.token, log=False)
                self.c["n_polls"] += 1
                if st != 200 or not body:
                    self.note(st)
                    continue
                if body.get("admitted"):
                    if self.admit_t is None:
                        self.admit_t = time.time()
                    # Once through the queue the visitor has the admission
                    # session (WR_SESSION_S) to buy, like a checkout timer.
                    self.deadline = max(self.deadline, time.time() + SESSION)
                    return True
                if body.get("expired"):
                    self.c["n_rejoin"] += 1
                    break  # rejoin at the back
            self.last_err = "queue"
        self.last_err = self.last_err or "queue"
        return False

    def step(self, method, path, name):
        """Retry one page until it succeeds or patience runs out."""
        while self.time_left() > 0:
            st, _ = self.req(method, path, name, self.token)
            self.note(st)
            if 200 <= st < 300:
                return "ok"
            if st == 410:
                return "sold_out"
            if st == 409:
                return "token_used"
            if st == 403 and MODE == "waitroom":
                self.c["n_rejoin"] += 1
                if not self.enter_queue():
                    return "fail"
                continue
            self.nap(self.backoff * random.uniform(0.75, 1.25))
        return "fail"

    def journey(self):
        if MODE == "waitroom" and not self.enter_queue():
            return "timed_out"
        pages = [("GET", "/api/home", "home"), ("GET", "/api/event/1", "event")]
        pages += [("GET", "/api/event/1", "event")] * self.extra_refreshes
        pages += [("POST", "/api/reserve", "reserve")]
        for i, (m, p, n) in enumerate(pages):
            res = self.step(m, p, n)
            if res != "ok":
                if res in ("sold_out", "token_used"):
                    return res
                return {"blocked": "blocked", "5xx": "error"}.get(self.last_err, "timed_out")
            if i < len(pages) - 1:
                if n == "event" and pages[i + 1][2] == "event":
                    self.nap(1.0)  # refresher reloading the seat map
                else:
                    self.nap(random.uniform(*self.think))
        return "success"

    @task
    def run_once(self):
        outcome = self.journey()
        done = time.time()
        writer("journeys", JOUR_COLS).writerow(
            [self.uid, self.cls, self.ip, int(self.shared), f"{self.patience:.2f}", f"{self.arrive:.3f}",
             f"{self.admit_t:.3f}" if self.admit_t else "", f"{done:.3f}", outcome,
             self.last_err] + [self.c[k] for k in
                               ("n_req", "n_429", "n_403", "n_5xx", "n_timeout", "n_polls", "n_rejoin")])
        try:
            self.client.client.close()
        except Exception:
            pass
        while True:  # this person is done; idle until the test ends
            gevent.sleep(3600)


class Buyer(Human):
    weight = W_BUYER
    cls = "buyer"


class Refresher(Human):
    weight = W_REFRESHER
    cls = "refresher"
    network_timeout = 5.0
    think = (0.5, 1.0)
    backoff = 0.5
    poll = 1.0
    extra_refreshes = 3


class BotBase(Client):
    abstract = True
    pool = ["10.0.0.1"]

    def ip_for_request(self):
        return random.choice(self.pool)  # rotating bots switch address per request

    def bot_loop(self, uid, ip_pool):
        """One scalper session: (queue ->) event -> reserve, forever."""
        self.pool = ip_pool
        while True:
            token = None
            if MODE == "waitroom":
                st, body = self.req("POST", "/queue/join", "queue_join")
                if st != 200 or not body:
                    gevent.sleep(0.1)
                    continue
                token = body["token"]
                t_join = time.time()
                while True:
                    gevent.sleep(BOT_POLL)
                    st, body = self.req("GET", "/queue/status", "queue_status", token, log=False)
                    if st == 200 and body and (body.get("admitted") or body.get("expired")):
                        break
                if not body.get("admitted"):
                    continue
                writer("requests", REQ_COLS).writerow(
                    [f"{t_join:.3f}", uid, self.cls, "bot_admitted", 200,
                     f"{time.time() - t_join:.4f}"])
            st, _ = self.req("GET", "/api/event/1", "event", token)
            if 200 <= st < 300:
                self.req("POST", "/api/reserve", "reserve", token)
                gevent.sleep(BOT_PAUSE)
            else:
                gevent.sleep(0.1)


class Bot(BotBase):
    fixed_count = N_BOTS
    cls = "bot"
    _n = itertools.count()

    @task
    def scalp(self):
        self.uid = self.new_uid()
        naive = next(Bot._n) % 2 == 0
        self.cls = "bot_naive" if naive else "bot_rotating"
        pool = [rand_ip()] if naive else [rand_ip() for _ in range(BOT_IP_POOL)]
        self.bot_loop(self.uid, pool)


class FarmBot(BotBase):
    """One scalper running FARM_K concurrent waiting-room sessions."""
    fixed_count = 1 if FARM_K > 0 else 0
    cls = "farmbot"

    @task
    def scalp(self):
        self.uid = self.new_uid()
        greenlets = []
        for k in range(FARM_K):
            sess = FarmSession(self.environment)
            sess.uid, sess.cls = self.uid, self.cls
            greenlets.append(gevent.spawn(sess.bot_loop, self.uid, [rand_ip()]))
        gevent.joinall(greenlets)


class FarmSession(BotBase):
    """Helper so each farmed session gets its own HTTP client and address."""
    abstract = True
    cls = "farmbot"


class Saturator(Client):
    """Calibration only: closed-loop journeys back-to-back, no think time.
    With enough of these the origin is saturated and its reservation rate is
    the server's capacity in journeys per second."""
    abstract = E.get("CALIBRATE", "0") != "1"
    cls = "saturator"
    network_timeout = 60.0

    @task
    def loop(self):
        self.uid = self.new_uid()
        self.ip = rand_ip()
        while True:
            self.req("GET", "/api/home", "home")
            self.req("GET", "/api/event/1", "event")
            self.req("POST", "/api/reserve", "reserve")
