# Verification log (feeds the Reflection / AI-usage appendix)

Each entry is a claim produced by an LLM (or suggested by the instructor), followed by what we checked it against and what we found.

## Sources for the traffic model (checked 2026-12-05)

1. **Claim (instructor feedback):** Live Nation's January 2023 written testimony to the Senate Judiciary Committee "may have real request and bot numbers."
   - **Checked against:** the written statement PDF, https://www.judiciary.senate.gov/download/testimony-berchtold-2023-01-24 (16 pp.). We extracted its text with `pdftotext`.
   - **Found:** the only traffic figure is relative, on p. 4: "We were then hit with three times the amount of bot traffic than we had ever experienced, and for the first time in 400 Verified Fan onsales they came after our Verified Fan access code servers." The statement gives **no absolute request counts and no bot share of traffic.** We therefore could not calibrate the bot fraction from it. Our bot mix is a stated assumption, and the paper says so.
   - The absolute numbers come from Ticketmaster's own post, "Taylor Swift | The Eras Tour Onsale Explained" (Nov 19, 2022), https://business.ticketmaster.com/press-release/taylor-swift-the-eras-tour-onsale-explained/ :
     - "3.5 billion total system requests – 4x our previous peak"
     - "Around 1.5 million people were sent codes"
     - "The remaining 2 million Verified Fans were placed on a waiting list"
     - "we estimate about 15% of interactions across the site experienced issues"
     - "the staggering number of bot attacks as well as fans who didn't have codes drove unprecedented traffic"

2. **Claim (LLM web-fetch subagent, from memory):** the DOI of Jung, Krishnamurthy & Rabinovich (WWW 2002) is 10.1145/511446.511457.
   - **Checked against:** the Crossref API.
   - **Found:** that DOI is **wrong**. The correct DOI is **10.1145/511446.511485**, in *Proceedings of the 11th International Conference on World Wide Web*, pp. 293–304, ACM, May 2002.

3. **Claim (LLM subagent):** Cloudflare Waiting Room refreshes queued users every 20 s and admits by "total active users" / "new users per minute."
   - **Checked against:** the Cloudflare docs pages listed in the subagent report. The subagent quoted "the user's browser automatically refreshes every 20 seconds" from https://developers.cloudflare.com/waiting-room/about/
   - **Found (confirmed, page re-fetched 2026-12-05):** the About page says "While in the waiting room, the user's browser automatically refreshes every 20 seconds" and that queued users are let in "in First In First Out (FIFO) order". The configuration-settings page says to set total active users to "75% of origin traffic capacity and adjust as needed."
   - **How we use it:** we admit at 75% of measured capacity. We poll every 5 s instead of every 20 s because our runs are time-compressed (patience is 30–90 s, mean 60 s), and the paper says so.

## Testbed checks (claims in Method/Results checked against the system or the data)

| Claim | How it was checked | Result |
|---|---|---|
| The origin cannot oversell | `tests/test_stack.py`: 100 concurrent reservations against 25 tickets | 25 × 200, 75 × 410 |
| The rate limiter allows exactly 1 + burst requests per address and does not affect other addresses | integration test | passes |
| The waiting room rejects missing and forged tokens, admits FIFO, and allows one purchase per token | integration test | passes |
| The admitter skips users who stopped polling, without using a slot | integration test (written wrong the first time; see reflection log) | passes |
| Origin capacity C = 9.9 purchases/s | `experiments/calibrate.py`, 5 / 20 / 50 / 100 closed-loop users | 9.875 / 9.825 / 10.075 / 9.70 |
| Locust was never the bottleneck | `cpu_locust` in `data/summary/runs.csv`, all 135 main runs | max 40% of one core, mean 10%, budget 400% |
| Every scheduled human was logged | `n_humans_logged == n_humans_expected` for all 135 main runs | true |
| The origin was saturated without the waiting room | `cpu_app` by level | 100% at ≥ 1×, 74% at 0.5×; waiting room 64–83% |
| No-defense failures are gateway timeouts | status codes of every failed legitimate page request, 135 main runs | 1,203,461 × 504; 429,346 client timeouts; 80 × 500; 36 × 409; 1 × 403 |
| No legitimate user hit the rate limiter in the main grid | count of 429s on buyer/refresher requests in the 45 rate-limit runs | 0 of 1,019,055 |
| No run in the paper was distorted by host sleep | `run_was_clean()` in `experiments/run.py`: duration within planned −5/+30 s and no gap > 15 s in CPU samples; re-checked on every saved run | 168/168 pass; 31 interrupted attempts were discarded and repeated |
| Every number in results.tex | read from `data/summary/*.csv` or computed from raw data with the scripts in `analysis/`; four claims in the first draft were corrected this way (see reflection log) | done |


## Final paper (checked 2026-12-12)
- **Teammate's quote from FOX 4 (Nov 15, 2022):** draft read "thousands of Swift fans expressing their frustration online." The article text says "Thousands of Swift fans expressed their frustration online." Corrected in the paper. Headline and date confirmed from the page.
