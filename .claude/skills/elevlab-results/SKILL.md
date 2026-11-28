---
name: elevlab-results
description: Run Elevator Lab simulations and produce results from plain language - one simulated day, a Monte Carlo batch, a paired comparison of algorithms, a re-score with another score profile, a leaderboard from saved results, or publishing a result to the shared library. Use when the user asks "how does X do on Y?", "compare these algorithms", "which is best on the lunch scenario?", "re-score with energy_saver", "replay the worst day" or "publish this result".
---

# Elevator Lab: results

Answer questions about performance by running the engine, then explain the numbers. Every run is
reproducible: the same building, scenario, algorithm, seed and days give the same run id and the
same numbers, on the CLI and in the browser.

## Workflow

1. **Resolve the inputs** from the user's words: the building (`examples/`, `shared/buildings/`),
   the scenario (`examples/`, `shared/scenarios/`) and the algorithms (`algorithms/`,
   `shared/algorithms/`). List the folders if the names are fuzzy. Check that the scenario fits
   the building:
   `.venv/bin/elevlab validate <building> <scenario>`.
2. **Pick the command:**
   | Question | Command |
   |---|---|
   | What happens on one day? | `elevlab run B S A [-r DAY] [--per-floor]` |
   | How good is it over many days? | `elevlab batch B S A -n 20 [--json out.json]` |
   | Which algorithm is better? | `elevlab compare B S A1 A2 [...] -n 20` (paired; first = baseline) |
   | Graded by other priorities? | add `--score-profile energy_saver` (or a .yaml) |
   | Rank saved results | `elevlab leaderboard files.json... [--score-profile P]` |
   | What if a setting changes? | use the elevlab-sweep skill |
   Prefix with `.venv/bin/`. Run anything over ~2 minutes in the background. `-j` sets the number of processes.
3. **Explain the result:**
   - Score: 0–100, higher is better (penalties can push it below 0). Times and distances: lower is better.
   - Use the 95 % intervals. In a comparison, a difference whose interval excludes 0 is real;
     otherwise say there's no clear difference.
   - Point to the cause: waits (avg/p95), unserved or stranded people, refusals by full cars,
     breakdowns, unroutable trips.
   - For a bad day, give the replay command: `elevlab run B S A -r <worst day>`. On the site, the
     batch result page links every day to the Live view.
4. **Publish a result** only if the user asks. Results in `shared/results/` show for everyone and
   feed the leaderboards:
   ```bash
   .venv/bin/elevlab batch B S A -n 20 --json shared/results/new.json
   # rename it to its run id, so the same run is never stored twice:
   python3 -c "import json,os;p='shared/results/new.json';os.rename(p,f\"shared/results/{json.load(open(p))['run_id']}.json\")"
   ```
   Publish one file per algorithm, from `batch` runs (a leaderboard puts them together). Use the
   same scenario seed and day count as the board you want to join (`benchmarks.yaml` uses 20).
5. **Report** the numbers in a small table with the conclusion first. Don't commit or push unless asked.

## Gotchas

- `-n` overrides the scenario's replications. Leaderboards only merge results with the same seed and day count.
- `--seed` gives a different set of days, so its results land on a different board.
- `unroutable_trips` > 0 means some trips were skipped because no elevator chain connects their
  floors. They aren't in the score; mention it.
