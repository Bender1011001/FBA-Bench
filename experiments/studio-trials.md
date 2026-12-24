# Does the pricing result hold across other orders?

The store starts with three products, $10,000 and three days of nominal stock. Customers draw their maximum prices around each product's list price. We compare two sets of decisions and keep every run, including ties.

[Open Compare](https://fbabench.com/studio/#compare) · [All paired records](../docs/studio/pairs.json) · [Market rules](../docs/STARTUP.md#what-is-measured) · [Python runner](../scripts/studio_trials.py)

## Results over 32 seeds

The same 56,732 customer offers were presented to each policy across 32 separate 30-day runs. Differences are A minus B. The last three columns are means of the 32 differences.

| A | B | Seeds with higher closing cash for A | Cash difference | Additional orders filled | Additional units remaining |
|---|---|---:|---:|---:|---:|
| Adaptive | List price | 32 of 32 | +$1,652.76 | +105.44 | −9.13 |
| Adaptive with a five-point markup | Adaptive | 0 of 32 | −$7,750.23 | −431.09 | +22.84 |

The adaptive rule changes the asking price based on opening stock. It discounts products with at least four days of nominal stock by 4% and adds 4% below one day. The markup adds five percentage points to whichever adjustment applies. Seemingly small price changes matter here because all customer budgets fall within 10% of list price.

For the markup comparison, the seller filled 17,863 orders against 31,658 without the markup. Both sides requested every order. Keeping the same offers lets us observe the effect of changing the decision rule, including its later effects on stock and purchasing.

## How the comparison works

1. Use seeds 1000 through 1031 for both sides. Replace the selected run's original seed. Keep the demand-surge scenario, opening cash, six-day stock target, horizon and fixed budget rule identical for the published studies.
2. Generate each market independently. Compare the count and the digest of the complete ordered offers, including order IDs, products, quantities and budget limits. A mismatch stops the study.
3. For every pair, record both runs' IDs and final totals in integer cents and physical units. Subtract the closing balances. The difference in closing cash equals the difference in cash movement because the opening balances are equal.
4. Count each seed once and summarize the differences over all 32. The adaptive runs are shared between the two comparisons. These are two questions about the same simulated markets.

The store buys inventory immediately and starts with stock on hand. Cash includes sales and restocking payments. It omits other business costs and assigns no closing value to unsold inventory. A higher balance alone cannot establish profitability. The results describe these synthetic rules and these seeds. They do not measure an AI model or predict retail demand.

## Reproduce or change the test

Run these commands from the checkout with Python 3.10 or later. The standard library is sufficient.

```sh
python scripts/studio_trials.py --check
python scripts/studio_trials.py --json
```

In [Studio](https://fbabench.com/studio/#compare), choose **32 seeds** and select a bar to inspect that pair. **Open pair** replays both sides and checks their totals. Use the study's **JSON** button to download the records or **CSV** for a spreadsheet. Money fields in the CSV name their units. The opening cash setting is in dollars. Computed amounts are in cents.

To repeat an exported comparison or calculate a different pair from two Studio settings files, substitute the downloaded file names below.

```sh
python scripts/studio_trials.py --verify pair.json
python scripts/studio_trials.py --settings a-settings.json b-settings.json --json
```

Custom studies can vary the policy, price adjustment and stock target. Keep the scenario, days, opening cash and fixed market identical. Seller-relative budgets shift when a policy changes the price, so they cannot support this matched comparison. The ordinary two-run view remains available for those cases.
