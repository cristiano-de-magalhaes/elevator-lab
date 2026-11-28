# Shared library

What people published from the site (or committed by hand). Everything here shows up for everyone
using the site, tagged **shared**; official benchmark results are tagged **official**.

| Folder | Contents |
|---|---|
| `buildings/` | building YAML |
| `scenarios/` | scenario YAML |
| `algorithms/` | Python algorithms (also run on the official benchmarks) |
| `scores/` | score profile YAML |
| `results/` | results: `<run_id>.json` (one algorithm on one scenario), `live-*.json` (a steered day) |

Items are normally added through [`inbox/`](../inbox/); you can also commit files directly, including
`elevlab batch … --json shared/results/name.json` output. Publishing an item with the same name
replaces the file; git keeps the history.
