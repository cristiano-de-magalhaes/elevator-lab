# Inbox

Drop `*.elevlab.json` bundles here to publish them (the site's **Share** page makes them).

On the next push to `main`, the [library workflow](../.github/workflows/library.yml):

1. checks every item in each bundle with the engine;
2. writes buildings, scenarios, algorithms, score profiles and results under [`shared/`](../shared/);
3. runs the official benchmarks ([`benchmarks.yaml`](../benchmarks.yaml)) for new algorithms;
4. commits the changes and redeploys the site.

A bundle that fails a check is moved to `inbox/rejected/` with a `.error.txt` file next to it explaining why.

Same thing locally: `elevlab inbox` then `elevlab bench`.
