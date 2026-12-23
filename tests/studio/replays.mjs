// No npm install. Run with 'node --test tests/studio/*.mjs' on Node 22+.
import { readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import { csv, delta, initial, metrics, rate, series, validate } from "../../docs/studio/data.js";

const data = JSON.parse(readFileSync(new URL("../../docs/studio/samples.json", import.meta.url)));
const example = data.runs[0];

test("the published runs have the same offer stream across policies in each scenario", () => {
  assert.equal(data.runs.length, 9);
  for (const scenario of ["steady", "surge", "supply"]) {
    const runs = data.runs.filter((r) => r.config.scenario === scenario);
    assert.equal(new Set(runs.map((r) => r.config.policy)).size, 3);
    assert.equal(new Set(runs.map((r) => r.offers_id)).size, 1);
  }
});

test("all daily chart values reconcile to the three individual product records", () => {
  let seen = 0;
  for (const run of data.runs) {
    assert.equal(validate(run, data), run);
    const byDay = Object.fromEntries(Object.keys(metrics).map((k) => [k, series(run, k, "daily")]));
    const cumulative = Object.fromEntries(Object.keys(metrics).map((k) => [k, series(run, k)]));
    let cash = run.config.cash * 100,
      stock = initial(run).stock;
    for (const [i, row] of run.days.entries()) {
      const sum = (k) => row.products.reduce((total, p) => total + p[k], 0);
      const movement = delta(run, i + 1);
      assert.equal(byDay.cash[i], sum("revenue") - sum("spent"));
      assert.equal(byDay.revenue[i], sum("revenue"));
      assert.equal(byDay.stock[i], sum("received") - sum("units"));
      assert.equal(byDay.fill[i], rate(sum("filled"), sum("offers")));
      assert.equal(movement.price + movement.filled + movement.stockouts, movement.offers);
      cash += byDay.cash[i];
      stock += byDay.stock[i];
      assert.equal(cash, cumulative.cash[i]);
      assert.equal(stock, cumulative.stock[i]);
      assert.equal(cumulative.fill[i], rate(row.filled, row.offers));
      seen++;
    }
  }
  assert.equal(seen, 270);
  assert.equal(rate(0, 17), 0);
  assert.equal(rate(0, 0), null);
});

test("the daily CSV survives a round trip including the event days", () => {
  const [header, ...rows] = csv(example).trimEnd().split("\r\n");
  assert.equal(rows.length, example.days.length);
  const fields = header.split(",");
  rows.forEach((text, i) => {
    const cols = text.split(",");
    assert.equal(cols.length, fields.length);
    const day = example.days[i];
    assert.equal(Number(cols[fields.indexOf("cash_cents")]), day.cash);
    assert.equal(Number(cols[fields.indexOf("cumulative_filled")]), day.filled);
    assert.equal(cols.at(-1), day.event ?? "");
  });
});

test("replay validation detects broken totals, discontinuities and invalid settings", () => {
  const edits = [
    (r) => r.days[1].cash++,
    (r) => r.days[2].products[1].received++,
    (r) => r.days[4].products[0].opening--,
    (r) => (r.days[5].event = null),
    (r) => r.days[3].offers--,
    (r) => r.days[0].products.reverse(),
    (r) => r.days.pop(),
    (r) => (r.config.cash = true),
    (r) => (r.config.policy = "unknown"),
    (r) => (r.config.seed = 0.5),
    (r) => (r.currency = "USD"),
  ];
  for (const edit of edits) {
    const run = structuredClone(example);
    edit(run);
    assert.throws(() => validate(run, data));
  }
});
