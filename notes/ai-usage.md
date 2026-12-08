# AI usage (draft for the paper's AI-usage appendix)

An LLM coding assistant (Claude, in Claude Code) was used for the Method, Results, and artifact parts of the project. A team member directed the work, set scope from the instructor's feedback, and approved each phase before it started.

## What the assistant did
- Wrote the testbed code: the FastAPI origin, the waiting room and admitter, the NGINX configs, the Locust traffic models, and the experiment runner. It also wrote the integration tests and the analysis and plotting scripts.
- Ran the calibration, pilots, and the 168-run experiment grid, and monitored them.
- Drafted `method.tex` and `results.tex` from the generated tables and figures.
- Looked up sources (Live Nation testimony, Ticketmaster's Eras Tour post, Cloudflare docs, Jung et al.) through web-fetch subagents.

## How its output was checked
- **Code:** four integration tests against the live stack (no oversell, rate-limit semantics, waiting-room token and FIFO rules, abandonment skip). The origin's capacity was measured, not assumed.
- **Sources:** every quote and bibliographic detail was re-fetched from the primary source. One LLM-recalled DOI was wrong and was corrected from Crossref. The instructor's suggestion that the testimony has bot counts turned out to be false. See `verification-log.md`.
- **Numbers in the paper:** every number in `results.tex` was read from `data/summary/*.csv` or recomputed from raw data. Four overstatements in the first draft were found and corrected this way (reflection log, item 8).
- **Measurement errors the assistant introduced and then caught:**
  - a bot metric that counted purchases made after the crowd had left (item 5);
  - runs silently corrupted by laptop sleep (item 6);
  - a fractional NGINX rate (item 7);
  - an initial patience model that starved the waiting room (item 1).

## Representative prompts
- "Create a plan that you'll execute to complete [Method/Data, Results/Evaluation, and the submission-ready artifact], following the professor's feedback."
- "go nuts do it all" (approval to run the full plan: testbed, grid, analysis, sections, release).
- Status and control during the overnight run: "how much longer", "pause", "resume".
