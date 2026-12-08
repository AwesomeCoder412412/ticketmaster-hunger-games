# Reflection log (raw material for the team's Reflection section)

Each entry gives what we tried, what happened (with numbers), and what we did instead. Raw data for every entry is in `data/raw/`.

## Things that did not work

1. **One patience timer for the whole visit starved the waiting room.**
   - **First version:** every simulated person gave up 60 s after arriving, whether they were queued or on the site.
   - **Pilot result** (waiting room, buyers + refreshers, 8× load; `data/raw/pilot_strict_patience/`): goodput was 257 reservations/min. The waiting room admits 446/min, and the origin core sat at only 59% busy.
   - **Why:** with FIFO admission under sustained overload, the front of the queue is always the people who arrived about 60 s ago, so nearly every admission went to someone with a few seconds of patience left. They were admitted and immediately ran out of time.
   - **What we did instead:** we gave admitted visitors the 60 s admission session to finish buying, which is how Ticketmaster's and Cloudflare's checkout timers work. Queue time is still capped at 60 s.
   - This is a modelling choice, and the paper states it. The strict-model numbers are kept so readers can compare.

2. **Our tooling broke before we started.**
   - Docker Desktop was not installed; only Colima was, and it was stopped with 2 CPUs. The `docker compose` plugin was a dangling link to the removed Docker Desktop, and Homebrew refused to install a replacement until the Xcode license was accepted with sudo.
   - **What we did instead:** we restarted Colima with 8 vCPUs and installed the official Compose binary from Docker's GitHub release after checking its SHA-256 checksum.

3. **All simulated users looked like one client to NGINX.**
   - Locust runs in one container, so every request has the same source IP. A per-IP rate limiter would have treated 7,000 people as one client and blocked nearly everyone.
   - **What we did instead:** each simulated person sends a synthetic address in `X-Client-IP`, and NGINX's `realip` module adopts it. The same mechanism produces the shared-address special case.

4. **First abandonment test asserted the wrong thing.**
   - The test expected the abandoned user to be skipped, but that user was at the front of the queue and was admitted, legitimately, before it could count as abandoned. We fixed the test, not the code, by putting an active user ahead of it.

5. **Our first bot metric was wrong, and it reversed a conclusion.**
   - Bots keep running until the end of a run, after every human has left. With the queue empty, a bot is admitted in under a second and buys every few seconds.
   - Counted over the whole run, bot share behind the waiting room was 40% at 4× (vs. 23% with no defense), which read as "the waiting room helps scalpers."
   - The giveaway was a farming bot whose sessions had a median queue time of 0.5 s while humans waited 40 s, which a FIFO queue cannot produce during the crowd. Splitting by time showed 556 of its 630 tickets came after the last human left.
   - **What we did instead:** bot metrics now count only the *contested period* (until the last human finished or gave up). Bot share behind the waiting room is then 5% vs. 11% with no defense: the opposite conclusion.

6. **Closing the laptop lid corrupted runs without any error.**
   - macOS sleeps the Docker VM. A run that spans a sleep looks normal to every tool but takes 500–1,300 s instead of 195 s, and some runs died after 13 s with zero sales.
   - **What we did instead:** a run is saved only if its length matches the plan and its 2 s CPU samples have no gap. 31 attempts were discarded and repeated. We added pause/resume scripts for moving the laptop.

7. **NGINX rejects fractional rates.** `rate=0.5r/s` makes NGINX refuse to start; the same rate must be written as `30r/m`. Three sensitivity attempts failed this way before we noticed.

8. **The first Results draft overstated four things,** caught by checking each sentence against the data: the origin was 59% busy (not 70%) behind the waiting room at 4×; the rate limiter was measurably better in one cell (refreshers at 1×), not identical everywhere; not literally all server errors were 504s (80 were 500s); and the waiting room served a smaller share of people at 8× too, not only up to 4×.

## Things that surprised us
- **The per-address rate limiter never fired under the heaviest load** (buyers + refreshers at 8×: 0% of users blocked). Once the origin is that slow, no client can exceed 1 request/s, because each request takes seconds to come back. The limiter only bites when the server is healthy.
- **Without a defense, gateway timeouts dominated failures.** At 8× with refreshers, 78% of people ended on HTTP 504s. NGINX could not even open a connection to the saturated origin within 5 s.
- **The waiting room is strict first-come-first-served under overload.** At 4×, no one who arrived after the first 45 s got a ticket (vs. 30% with no defense, which behaves like a lottery).
- **About half the waiting room's admissions at 4× went to people who had already left.** The admitter only notices after 12.5 s without a poll. Every buyer who actually saw an admission bought, so faster abandonment detection would turn idle origin capacity straight into tickets.
- **The waiting room's admission rate matters more than the choice of defense.** At 1.0 C instead of 0.75 C it beat no defense on goodput (532 vs. 395 per min) with zero server errors.
- **Admitted refreshers still overload the origin.** The waiting room budgets people, not requests, so p95 latency behind it was 3–5 s with refreshers vs. ≤ 1.3 s with ordinary buyers.
- **Fewer people got tickets behind the waiting room even when its steady-state goodput was higher** (8×), because after the crowd stops, an undefended site serves the remaining retriers at full capacity while the waiting room stays at 75%.

## Claims checked (see verification-log.md for sources)
- **Instructor's suggestion that the Live Nation testimony has request and bot numbers:** it has only the relative "three times the amount of bot traffic" figure (p. 4). No counts and no share.
- **LLM-recalled DOI for Jung et al.:** wrong. Crossref gives 10.1145/511446.511485.
- **LLM-reported Cloudflare quotes (20 s refresh, 75% of capacity):** confirmed by re-fetching the pages.
- **Method-section claim that Locust was never the bottleneck:** checked against `cpu.csv` for every run (see Results §validity).
