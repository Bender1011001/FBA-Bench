# FBA-Bench Studio

[Open Studio](https://fbabench.com/studio/) to simulate a shop with the T2 order processor. Nine examples open immediately. Custom runs use the same Python market code in the browser or on your computer. You do not need a model account, a database or a build step.

## Try the browser version

Choose **New run**, set **Price adjustment** to **+5%**, check **Compare with the current run** and select **Run simulation**. Run A uses the changed setting. Run B keeps the original. With the default seed and market, filled orders fall from 951 to 540 for the same 1,706 customer offers. The policy still responds to stock, so the final price can also change as inventory moves.

The first custom run loads about 6 MB of [Pyodide](https://pyodide.org/en/stable/usage/webworker.html) from jsDelivr. A worker checks the default run and its customer offers before running your settings in the tab. Studio sends no settings or imported files to a simulation server. If the download is unavailable, **Use example settings** preserves the chosen scenario and policy. The local launcher works offline.

## Run locally

Download and extract the [Studio ZIP](https://fbabench.com/FBA-Bench-Studio.zip). The [full source](https://github.com/Bender1011001/FBA-Bench) includes the optional development tools. Use Python 3.10 or newer. On Windows, double-click `FBA-Studio.cmd`. From any terminal in the project directory, run

```sh
python scripts/studio.py --open
```

The browser opens at [127.0.0.1:8765](http://127.0.0.1:8765/). Press Ctrl+C in the terminal to stop. For a busy port, use `--port 0 --open`. Saved runs are specific to the browser, host and port. Export before changing machines or clearing browser data.

## Try an experiment

1. Start on **Demand surge** with **Adaptive** pricing. Select **Revenue** or **Order fill rate** to change the chart. Use **Play**, the day slider or the arrow keys to inspect a morning’s stock and the day’s orders.
2. Select **Day 6** in Market events. The item is selected after the day’s orders are drawn. Step to day 7 to see the first affected orders. Choose a product to see the selling price, stock purchases and unfilled orders.
3. Open **Compare**. Run A and Run B have matching offer streams when the ordered lists of customer budgets, quantities, products and order IDs agree. A different stream changes the interpretation. For unequal durations the table stops at the shorter run.
4. Use **New run** to change the market, seed, duration, opening cash, price adjustment or stock target. **Export** saves a replay, settings or daily CSV. Use **Run library** to reopen a replay, including a local run on the published site. Imported data is checked for arithmetic consistency. Only a fresh simulation can confirm the result for those settings.

## Repeat across seeds

In **Compare**, choose **32 seeds**. Use a fixed market on both sides with identical opening cash, scenario and duration. Change the policy, adjustment or stock target. Studio checks that both runs for each seed face the same ordered customer offers. Select a bar and **Open pair** to review both daily histories. Download JSON from the study panel and run `python scripts/studio_trials.py --verify pair.json` with your file name to reproduce it. Use `python scripts/studio_trials.py --check` to verify both [published studies](https://github.com/Bender1011001/FBA-Bench/blob/main/experiments/studio-trials.md).

## What is measured

The three pricing policies are fixed rules. All request every order. Each order contains one or two units. Customers draw a budget per unit within 10% of the market reference. A buyer with too little budget leaves before stock is checked. All transactions use US dollars. Records and CSV money columns use integer cents.

| Setting | Meaning |
| --- | --- |
| Adaptive | Add four percentage points below one day of stock. Subtract four at four days or more. Otherwise use the list price. |
| List price or discount | Charge list price or 5% less. All policies also apply the configured price adjustment relative to list price. |
| Stock target | Opening inventory is three days of nominal demand. Order up to the target at or below the lower of two days or half the target. Set zero to turn purchasing off. |
| Demand surge | On days 6, 16, 26 and so on, choose an item. Multiply its demand by 2.5 for the next three days. |
| Supply shock | The chosen item costs 60% more to restock for four days, including the event day. |
| Customer budgets | Fixed uses list price. Seller-relative uses the price at the start of the day. The decision that follows cannot rewrite those budgets. |

Cash changes by sales minus purchases of new stock. The store starts with inventory on hand. A cash increase is not a measure of accounting profit. Fill rate counts orders, including those above budget in the denominator. A missing agent output in the separate February archive is never treated as a zero.

## Verify or export without a browser

```sh
python scripts/studio.py --check --json
python scripts/studio.py --run experiments/studio-settings.json --output first-run.json
```

The check reproduces the nine published replays and compares the saved data. The second command writes a new file and refuses an existing name. Replace the example with exported settings to repeat another run. The default run closes with $30,597.40 cash after filling 951 of 1,706 orders. Results reflect the supplied prices, costs and synthetic demand.

[Studio model](https://github.com/Bender1011001/FBA-Bench/blob/main/scripts/studio_model.py) · [T2 market](https://github.com/Bender1011001/FBA-Bench/blob/main/scripts/run_t2_agentic_sim.py) · [Optional backend setup](https://github.com/Bender1011001/FBA-Bench/blob/main/DEV_SETUP.md)
