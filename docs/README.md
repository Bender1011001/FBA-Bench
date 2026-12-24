# FBA-Bench documentation

FBA-Bench simulates the decisions an e-commerce seller makes about prices and inventory. The T2 market experiment and the event-driven simulator are separate programs. Their outputs answer different questions.

## Explore the simulator

[Open Studio](https://fbabench.com/studio/) to inspect an order stream, see a stock purchase change the cash balance and compare pricing policies. Follow the [Studio guide](STARTUP.md) to compare a price change in the browser or run the same market offline.

## Start with the pricing experiment

[Review the protocol and data](https://github.com/Bender1011001/FBA-Bench/tree/main/experiments) or rerun these commands from the repository root with Python 3.10 or newer.

```sh
python scripts/price_response.py --check
python scripts/price_anchor_check.py --check
python scripts/audit_t2_records.py --check
```

The first two checks use generated orders and fixed random seeds. The third reconciles the six archived February 2026 summaries with their detail files. Two records contain parsing errors and two lack the requested output. The archive does not support a model ranking.

## Develop and verify

[Check a benchmark result](benchmarking_system.md) by hand. The two offline commands trace a rejected score, ad charges, shipments and forecast errors.

Try [the three-episode example](scenarios_system.md) to see how profit and satisfaction affect a score. You can also [check delayed recall](cognitive_memory.md#experimental-memory-suite) with a synthetic receipt and 48 different delays.

- [Development setup](https://github.com/Bender1011001/FBA-Bench/blob/main/DEV_SETUP.md) covers Poetry, isolated tests and the wheel check.
- [Choosing a comparison](https://github.com/Bender1011001/FBA-Bench/blob/main/experiments/validation.md) explains paired runs, numerical tolerances and statistical tests.
- [Publishing and previewing the study](leaderboard_publisher.md) explains the derived JSON and optional run monitor.
- [Architecture](architecture.md) and the [codebase map](codebase_map.md) describe the larger simulator. The [API reference](api/README.md) covers the simulation service.

The offline checks use no model provider. A provider-backed run may incur charges. The historical runbooks describe optional configurations. Verify their requirements against the current setup guide before using them.

[License](https://github.com/Bender1011001/FBA-Bench/blob/main/LICENSE) · [Terms](terms.md) · [Privacy](privacy.md) · [Disclaimer](disclaimer.md)
