---
name: elevlab-score-profile
description: Create or change an Elevator Lab score profile - how raw metrics (waiting time, time to destination, crowding, energy, unserved people, freight waits...) become one 0-100 score. Use when the user wants to grade algorithms by their own priorities ("waiting matters most", "we care about energy", "never leave anyone behind", "punish long waits over 2 minutes", "freight must be fast"), or wants to know how a score is computed.
---

# Elevator Lab: score profile

A score profile turns a day's metrics into a number from 0 to 100 (higher is better; penalties can
go below 0). Results store every day's raw metrics, so any saved result can be re-scored with a new
profile without simulating again.

The format and every scorable metric are in [reference.md](reference.md). Read it before writing.

## Workflow

1. **Translate priorities into rules.** For each thing the user cares about, pick a metric with a
   `target` (100 points at or better) and a `worst` (0 points at or worse). Give weights that
   reflect the stated priorities. They are relative and don't have to sum to 1. Things that must
   never happen are better as `penalties` (points off per unit).
   Ground targets in reality, using the built-ins (`engine/elevlab/scoring/builtin_scores/`) and
   real results as a guide: an average wait of 25 s is excellent and 120 s is bad; a p95 of
   60–300 s; time to destination 60–240 s.
2. **Look at actual numbers** so the profile separates algorithms instead of scoring everything 0
   or 100. Run a short comparison and see where the metrics fall:
   ```bash
   .venv/bin/elevlab compare examples/tower_a.yaml examples/workday_morning.yaml algorithms/nearest_car.py algorithms/round_robin.py -n 5
   ```
3. **Write** `shared/scores/<slug>.yaml` (the site lists it under Score profiles after a push).
   `name` should be a short lowercase identifier (`wait_first`). Add a `description` and a
   comment per line explaining the choice.
4. **Check and try it** by re-scoring saved results (no simulation needed), or with a batch:
   ```bash
   .venv/bin/elevlab leaderboard shared/results/*.json --score-profile shared/scores/<slug>.yaml
   .venv/bin/elevlab batch examples/tower_a.yaml examples/workday_morning.yaml algorithms/nearest_car.py -n 5 --score-profile shared/scores/<slug>.yaml
   ```
   A load error names the bad line. If every algorithm scores ~0 or ~100, move targets and worsts.
5. **Report** the rules in a short table (metric, target, worst, weight, why), the scores it gives
   the baselines, and how to use it: `--score-profile <file>` on the CLI, or "Score with" on the
   site's result and leaderboard pages. Don't commit or push unless asked.

## Gotchas

- `target` and `worst` must differ. For higher-is-better metrics (e.g. `served`), set target above worst.
- A metric with no value that day (e.g. freight metrics without freight) scores 0 points, which
  drags the average down. Only include freight or transfer metrics for scenarios that have them.
- `custom_python` is for rules the table can't express. It must define `score(metrics, base)`
  and return a number. Keep it short and deterministic.
- Scenarios refer to score profiles by built-in name only. A custom profile is applied with
  `--score-profile` or the site's menus.
