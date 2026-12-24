import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { calculate, checkStudy, eligibility, studyCsv, summarize } from "../../docs/studio/trials.js";

const load = (file) =>
  JSON.parse(readFileSync(new URL("../../docs/studio/" + file, import.meta.url)));
const book = load("samples.json");
const [base, price] = load("pairs.json");

test("two studies use exactly the same customers across all three policies", () => {
  for (const s of [base, price]) {
    assert.equal(checkStudy(s, s.a, s.b), s);
    assert.equal(new Set(s.pairs.map((row) => row.offers_id)).size, 32);
  }
  for (const [i, row] of base.pairs.entries()) {
    assert.equal(row.seed, 1000 + i);
    assert.equal(row.offers_id, price.pairs[i].offers_id);
    assert.deepEqual(row.a, price.pairs[i].b);
  }
  const a = summarize(base),
    b = summarize(price);
  assert.equal(a.offers, 56732);
  assert.equal(a.cash * 32, 5288816);
  assert.equal(a.higher, 32);
  assert.equal(a.filled * 32, 3374);
  assert.equal(a.stock * 32, -292);
  assert.equal(b.lower, 32);
  assert.equal(b.cash * 32, -24800720);
  assert.equal(b.stock * 32, 731);
  assert.equal(b.filled * 32, -13795);
});

test("the calculator refuses unmatched streams before publishing a pair", async () => {
  let n = 0;
  const simulate = async (config) => {
    const sample = structuredClone(book.runs[n++]);
    sample.config = config;
    if (n === 2) sample.offers_id = "0".repeat(64);
    return sample;
  };
  await assert.rejects(
    calculate(base.a, base.b, book, simulate, new AbortController().signal, () =>
      assert.fail("Unexpected partial result")
    ),
    /streams differ at seed 1000/
  );
  assert.equal(n, 2);
});

test("a pair must keep the market, cash and duration fixed", () => {
  assert.equal(eligibility(base.a, base.b), "");
  assert.equal(eligibility(base.a, { ...base.a, stock_days: 3 }), "");
  for (const changes of [{ market: "seller" }, { days: 12 }, { cash: 100 }, { scenario: "steady" }]) {
    assert.ok(eligibility(base.a, { ...base.b, ...changes }));
  }
  assert.ok(eligibility(base.a, { ...base.a, seed: 5 }));
});

test("a missing seed, altered cash or lost order invalidates the record", () => {
  for (const change of [
    (s) => s.pairs.pop(),
    (s) => s.pairs[3].seed++,
    (s) => s.pairs[3].b.cash++,
    (s) => s.pairs[3].a.price--,
    (s) => (s.pairs[3].offers_id = "missing"),
  ]) {
    const s = structuredClone(base);
    change(s);
    assert.throws(() => checkStudy(s, base.a, base.b));
  }
});

test("CSV names units and includes the settings, seed and cash difference", () => {
  const [header, ...rows] = studyCsv(price)
    .trim()
    .split("\r\n")
    .map((line) => line.split(","));
  assert.equal(rows.length, 32);
  for (const [i, cols] of rows.entries()) {
    const row = Object.fromEntries(header.map((key, j) => [key, cols[j]]));
    assert.equal(cols.length, header.length);
    assert.equal(+row.seed, i + 1000);
    assert.equal(+row.a_adjustment, 5);
    assert.equal(+row.b_adjustment, 0);
    assert.equal(+row.a_cash_dollars, 10000);
    assert.equal(+row.a_cash_cents - +row.b_cash_cents, +row.a_minus_b_cash_cents);
    assert.equal(row.offers_id, price.pairs[i].offers_id);
  }
});
