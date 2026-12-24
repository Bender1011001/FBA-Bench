# T2 pricing control and saved records

[Studio's 32-seed comparisons](studio-trials.md) test how adaptive pricing, a fixed list price and a markup affect a three-product shop. The control below isolates the budget rule for a single product.

## A market independent of the seller's price

Use the optional `market_reference_price` on a product in the T2 settings. The following example shows one product in the settings list.

```yaml
products:
  - sku: sample
    name: Sample
    cost: 2
    price: 11
    market_reference_price: 10
    stock: 100000
    daily_demand: 40
```

The seller asks 11. The market draws customer budgets between 9 and 11, rounds to cents and centers competitor prices on 10. A later seller price change affects the price check on an order but leaves the reference at 10. Products without a reference retain the historical rule of centering future draws on the current seller price. A configured reference must be finite and at least 0.01. The model runner records explicit references by product in `benchmark_info.market_reference_prices`.

The [price sweep](../scripts/price_response.py) uses 32 additional seeds (32–63). It runs ten prices under each rule. Each seed covers 30 days, one product and no random events or restocking. Orders are requested in full, with ample starting stock. The checks reject unmatched quantities, products or order IDs. They also compare every customer limit and competitor price across the fixed-market runs, and verify that both rules produce identical draws at the control price.

![Order fill rates in the two markets](t2_price_response.svg)

At 11, an unrounded budget above 10.995 rounds to 11.00. The final 0.005 of a uniform interval of width 2 accounts for approximately 0.25% of all offers. The runner accepts 100 of 37,959 (0.26%). At 20, no fixed-market offer qualifies. This is a property of the assumed distribution. It provides no evidence about real price elasticity or profitability.

Run `python scripts/price_response.py --check` to recompute all [per-seed counts](t2_price_response.json) and the SVG. Use `--json` to inspect the rows or `--write` to replace the two generated files after a deliberate change. The [executed notebook](../analysis_example.ipynb) walks through the controls. The [market tests](../tests/unit/test_t2_market_reference.py) also check repricing within a run and mixes of fixed and seller-relative products.

## Why double the starting price?

An independent set of customer budgets should put a ceiling on what buyers will pay. Under the historical rule, the [T2 runner](../scripts/run_t2_agentic_sim.py) draws an order's maximum price between 90% and 110% of the product's current price and rounds to cents. Competitor prices also move with the seller. This makes it difficult to interpret a high return as evidence of pricing skill.

[The test](../scripts/price_anchor_check.py) uses the same `MarketSim` class as the model runner. It sets the starting price before the first offer and keeps it fixed. It exercises the runner's daily order generation, competitor updates, price checks and stock accounting. There are no model calls.

1. Generate offers with a seller price of 10 and request every order.
2. Set the starting price to 20 in an independent copy of the market with the same seed. Generate new offers and request them all.
3. Run the seller at 20 again, with the same competitor updates as in step 2. Supply the original offers from step 1 to the order processor.

The first condition gives customer limits from 9 through 11. No original offer can clear a price of 20. In the second condition the range moves to 18 through 22. That is why doubling the price can leave the fulfillment fraction near half. Rounding changes a few borderline decisions. A price change within a day leaves already generated offers intact.

## Reproduction

From the repository root, run the checks with Python 3.10+. Add `--json` to view the individual rows. A mismatch with the saved records returns a nonzero status.

```sh
python scripts/price_anchor_check.py --check
python scripts/audit_t2_records.py --check
```

Each of 32 seeds (0 through 31) covers 30 days. There is one product with 100,000 units in stock, unit cost 2, a daily demand parameter of 40 and no restocking. Random events are disabled and the demand multiplier is 1. The program checks matching order IDs, products and quantities in the paired streams, and rejects stockouts or replenishment costs. The outcome is the number of **orders** fulfilled. Orders can contain one or two units.

[Per-seed output](t2_price_anchor.json) includes every seed. All three conditions contain 37,895 offers. The result is specific to this runner and test configuration. It cannot tell us how the historical model ranking would change under an alternative demand model.

## What counts as a completed model record?

The [inventory](t2_inventory.json) compares the [saved summary](../public_results/agentic/openrouter_tier_runs/t2/summary.json) against the matching model files. The original records are unchanged.

| Model slug | What the saved files show |
|---|---|
| `anthropic/claude-opus-4.6` | Same run, success, no recorded errors |
| `deepseek/deepseek-r1` | Missing output, different run IDs |
| `google/gemini-3-pro-preview` | Success with a parsing error |
| `meta-llama/llama-3.3-70b-instruct` | Same run, success, no recorded errors |
| `openai/gpt-5.2` | Missing output, different run IDs |
| `x-ai/grok-4.1-fast` | Success with a parsing error |

The [checker](../scripts/audit_t2_records.py) pairs files by model ID, rejects duplicates and reports run identity separately from error status. Passing `--check` means the classification matches the saved inventory. The two records without reported errors still lack a fresh independent replay. No cross-model ranking is inferred.
