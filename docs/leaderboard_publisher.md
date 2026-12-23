# Pricing study and run monitor

## Build the static site

From the repository root, use Python 3.10 or newer. The build uses the standard library. There are no model calls.

```sh
python generate_github_pages.py --check --json
python generate_github_pages.py
python -m http.server 8080 --bind 127.0.0.1 --directory docs
```

Open [the study](http://127.0.0.1:8080/) or [the run monitor](http://127.0.0.1:8080/monitor.html). Stop the preview with Ctrl+C. The first command compares the tracked study and derived feed with their inputs without writing files. The second refreshes the published files. If the first fails after a planned data change, verify the inputs, rebuild and run the check again.

The study uses `experiments/t2_price_response.json` and `experiments/t2_inventory.json`. The generator checks the paired controls and per-seed totals before filling `site/study.html.in`. Edit the template, `docs/study.css` and `docs/study.js` to change the presentation. The chart, price table and archive remain readable without JavaScript.

## Read the monitor

The default feed is `docs/api/leaderboard.json`. The monitor accepts `?mode=agentic` or `?mode=prompt`. If a requested mode is unavailable, the monitor says so. An optional `docs/api/live.json` provides progress. A build timestamp describes when a snapshot changed. Each row has its own observation time.

The historical JSON keys `rankings` and `top10.json` remain available to clients. Check `ranked` before using order or aggregate scores.

| Record status | Meaning |
|---|---|
| `completed` | The run reported success and a finite primary score without recorded errors. |
| `recorded_errors` | The run reported success and a score alongside errors. |
| `missing_output` | The run failed or the primary score is unavailable. Its score is null. |
| `in_progress` | An unfinished run may report `profit_so_far`. It has no final score. |

Only a finished snapshot containing complete observations from one identified run can receive ranks. Equal primary scores share a rank. Missing secondary values remain null. For an incomplete snapshot the top-ten list is empty, ranking fields and performance aggregates are null, and the original observations remain available. Check the experimental design separately before comparing performance.

## Update an independent local snapshot

The public build reads `public_results/`. For local batch output, write to a separate directory and inspect the JSON before sharing.

```sh
python tools/build_live_leaderboard.py --tier T2 --results-root results/openrouter_tier_runs --live-json results/live.json --output-leaderboard results/preview/leaderboard.json --output-top10 results/preview/top10.json --json
```

Completed records take precedence over progress for the same model. The [original records](https://github.com/Bender1011001/FBA-Bench/tree/main/public_results) remain separate from generated feeds.
