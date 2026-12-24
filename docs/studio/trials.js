// Repeat each decision rule under identical, independently seeded customer orders.
import { count, money, signed, validate } from "./data.js";

const FORMAT = "fba-studio-pairs/1";
const costs = ["cash", "revenue", "spent"];
const counts = ["stock", "filled", "stockouts", "price", "units"];
const fields = [...costs, ...counts];
const inputs = ["scenario", "policy", "market", "cash", "days", "adjustment", "stock_days"];
const seeds = Array.from({ length: 32 }, (_, i) => 1000 + i);
const rule = (c) => Object.fromEntries(inputs.map((k) => [k, c[k]]));
const same = (a, b) => inputs.every((k) => a[k] === b[k]);
const average = (rows, key) => rows.reduce((sum, p) => sum + p.a[key] - p.b[key], 0) / rows.length;

export function eligibility(a, b) {
  if (a.market !== "fixed" || b.market !== "fixed")
    return "Choose fixed budgets on both sides. Seller-relative budgets can change with the policy.";
  if (a.scenario !== b.scenario || a.cash !== b.cash || a.days !== b.days)
    return "Choose the same market scenario, duration and opening cash for both runs.";
  if (same(a, b))
    return "Change the pricing policy, price adjustment or stock target. Repeats replace the original seed on both sides.";
  return "";
}

function endpoint(run) {
  const end = run.days.at(-1);
  return { id: run.id, ...Object.fromEntries(fields.map((k) => [k, end[k]])) };
}
export function checkStudy(record, a, b) {
  if (
    record?.format !== FORMAT ||
    !same(record.a, a) ||
    !same(record.b, b) ||
    eligibility(a, b) ||
    record.pairs?.length !== seeds.length
  )
    throw new Error("The paired study does not match these settings.");
  for (const [i, p] of record.pairs.entries()) {
    if (
      p.seed !== seeds[i] ||
      !Number.isSafeInteger(p.offers) ||
      p.offers < 1 ||
      !/^[0-9a-f]{64}$/.test(p.offers_id)
    )
      throw new Error("Missing or inconsistent market at seed " + seeds[i] + ".");
    for (const result of [p.a, p.b]) {
      if (
        !/^[0-9a-f]{12}$/.test(result.id) ||
        fields.some(
          (k) => !Number.isSafeInteger(result[k]) || result[k] < 0 || result[k] > 1_000_000_000
        ) ||
        result.cash !== a.cash * 100 + result.revenue - result.spent ||
        result.price + result.stockouts + result.filled !== p.offers ||
        result.units < result.filled ||
        result.units > 2 * result.filled
      )
        throw new Error("Totals do not balance at seed " + p.seed + ".");
    }
  }
  return record;
}

export async function calculate(a, b, book, simulate, signal, step) {
  const reason = eligibility(a, b);
  if (reason) throw new Error(reason);
  const study = { format: FORMAT, a: rule(a), b: rule(b), pairs: [] };
  for (const seed of seeds) {
    const pair = [];
    for (const config of [a, b]) {
      signal.throwIfAborted();
      const input = { ...config, seed };
      const result = validate(await simulate(input, signal), book);
      if (!same(input, result.config) || result.config.seed !== seed)
        throw new Error("Unexpected configuration at seed " + seed + ".");
      pair.push(result);
    }
    const [x, y] = pair;
    const offers = x.days.at(-1).offers;
    if (x.offers_id !== y.offers_id || offers !== y.days.at(-1).offers)
      throw new Error("Order streams differ at seed " + seed + ". Comparison stopped.");
    study.pairs.push({ seed, offers, offers_id: x.offers_id, a: endpoint(x), b: endpoint(y) });
    step(study.pairs.length);
  }
  return checkStudy(study, a, b);
}

export function summarize(study) {
  const rows = study.pairs;
  const diffs = rows.map((row) => row.a.cash - row.b.cash);
  return {
    cash: average(rows, "cash"),
    stock: average(rows, "stock"),
    filled: average(rows, "filled"),
    higher: diffs.filter((n) => n > 0).length,
    lower: diffs.filter((n) => n < 0).length,
    tied: diffs.filter((n) => !n).length,
    offers: rows.reduce((s, p) => s + p.offers, 0),
    diffs,
  };
}

export function studyCsv(study) {
  const columns = ["seed", "offers", "offers_id"];
  const side = (k) => [
    k + "_id",
    ...inputs.map((name) => k + "_" + name + (name === "cash" ? "_dollars" : "")),
    ...fields.map((name) => k + "_" + name + (costs.includes(name) ? "_cents" : "")),
  ];
  const row = (p, k) => [
    p[k].id,
    ...inputs.map((name) => study[k][name]),
    ...fields.map((name) => p[k][name]),
  ];
  return (
    [
      [...columns, ...side("a"), ...side("b"), "a_minus_b_cash_cents"],
      ...study.pairs.map((p) => [
        p.seed,
        p.offers,
        p.offers_id,
        ...row(p, "a"),
        ...row(p, "b"),
        p.a.cash - p.b.cash,
      ]),
    ]
      .map((row) => row.join(","))
      .join("\r\n") + "\r\n"
  );
}

const decimal = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});
function chart(data) {
  const bound = Math.max(...data.diffs.map(Math.abs), 1);
  const tick =
    Math.ceil(bound / (bound >= 100000 ? 100000 : 10000)) * (bound >= 100000 ? 100000 : 10000);
  const low = data.lower ? -tick : 0;
  const high = data.higher || !data.lower ? tick : 0;
  const y = (n) => (100 * (high - n)) / (high - low);
  const zero = y(0);
  const marks = [...new Set([high, 0, low])].map(
    (n) => `<span class="trial-grid" style="top:${y(n)}%">${money(n).replace(".00", "")}</span>`
  );
  const bars = data.diffs.map(
    (n, i) =>
      `<button type="button" tabindex="-1" data-seed="${i}" aria-label="Seed ${seeds[i]}, ${signed(n)}" title="Seed ${seeds[i]} · ${signed(n)}"><em class="${n < 0 ? "loss" : n ? "gain" : "even"}" style="top:${Math.min(y(n), zero)}%;height:${Math.abs(y(n) - zero)}%"></em></button>`
  );
  return `<div class="trial-chart" aria-label="Cash differences in seed order">${marks.join("")}${bars.join("")}</div>
    <div class="trial-axis"><span>Seed 1000</span><span>1031</span></div>`;
}
function results(study, source) {
  const s = summarize(study);
  const item = (label, value) => `<div><span>${label}</span><strong>${value}</strong></div>`;
  return `<div class="trial-metrics">
    ${item("Mean cash difference", signed(s.cash))}
    ${item("A closed higher", s.higher + " / 32")}
    ${item(
      "Mean order difference",
      signed(s.filled, (n) => decimal.format(n))
    )}
    ${item(
      "Mean stock difference",
      signed(s.stock, (n) => decimal.format(n))
    )}
    </div>
    <div class="trial-caption"><b>Closing cash · A minus B</b><span>${s.higher} higher · ${s.tied} tied · ${s.lower} lower</span></div>
    ${chart(s)}
    <div class="trial-inspect">
      <select id="seed-choice" aria-label="Inspect a paired seed">${study.pairs.map((p, i) => `<option value="${i}">Seed ${p.seed}</option>`).join("")}</select>
      <div id="seed-info" aria-live="polite"></div>
      <button type="button" class="btn small" id="seed-open">Open pair</button>
    </div>
    <p class="fine">${source} · ${count(s.offers)} offers per policy. Differences are A minus B. Cash changes by sales less stock purchases. The balance excludes the value of remaining inventory.</p>`;
}

export class StudyPanel {
  constructor(node, book, options) {
    this.node = node;
    this.book = book;
    this.options = options;
    this.recent = [];
  }
  cancel() {
    this.active?.abort();
    this.active = null;
  }
  show(a, b) {
    this.cancel();
    const reason = eligibility(a, b);
    const node = this.node;
    const { compute, download, openPair, needsPython } = this.options;
    const title = "Repeat across 32 seeds";
    if (reason) {
      node.innerHTML = `<h2>${title}</h2><p class="fine">${reason}</p>`;
      return;
    }
    const candidates = [
      ...this.recent,
      ...this.book.published.map((record) => ({ record, source: "Published" })),
    ];
    let match = candidates.find((e) => same(e.record.a, a) && same(e.record.b, b));
    if (!match) {
      const reversed = candidates.find((e) => same(e.record.a, b) && same(e.record.b, a));
      if (reversed) {
        const r = reversed.record;
        match = {
          source: reversed.source,
          record: { ...r, a: r.b, b: r.a, pairs: r.pairs.map((p) => ({ ...p, a: p.b, b: p.a })) },
        };
      }
    }
    const study = match?.record;
    node.innerHTML = `<div class="trial-heading"><h2>${title}</h2>
    <div class="trial-actions">${study ? '<button class="btn small" id="trials-json">JSON</button><button class="btn small" id="trials-csv">CSV</button>' : ""}
      <button class="btn small primary" id="trials-run">${study ? "Recompute" : "Run 32 pairs"}</button></div></div>
    <p class="fine">Each pair uses the same offers on both sides. Seeds 1000–1031 replace the selected seeds. All other settings stay as shown.</p>
    <p id="trial-network" class="fine" ${needsPython() ? "" : "hidden"}>Calculating new results or opening a pair loads Python in this tab (about 6 MB from jsDelivr on first use).</p>
    <div class="trial-working" hidden><progress max="32" aria-label="Completed seeds"></progress><span id="trial-status" role="status"></span><button id="trials-cancel" class="btn small">Cancel</button></div>
    <p role="alert" id="trial-error" hidden></p>
    ${study ? results(study, match.source) : ""}`;
    const get = (selector) => node.querySelector(selector);
    const status = get("#trial-status"),
      meter = get("progress"),
      error = get("#trial-error");
    const network = get("#trial-network");
    const work = get(".trial-working"),
      start = get("#trials-run"),
      inspect = get("#seed-open");
    const run = async (job) => {
      if (this.active) return;
      this.options.clearNotice();
      const controller = new AbortController();
      this.active = controller;
      const { signal } = controller;
      error.hidden = true;
      work.hidden = false;
      meter.removeAttribute("value");
      start.disabled = true;
      if (inspect) inspect.disabled = true;
      status.textContent = "Preparing the market…";
      const report = (text) => {
        if (!signal.aborted) status.textContent = text;
      };
      const simulate = (input, s) =>
        compute(input, s, (text) => {
          if (!meter.hasAttribute("value")) report(text);
        });
      try {
        await job(simulate, signal);
      } catch (err) {
        if (!signal.aborted) {
          error.textContent =
            err instanceof TypeError
              ? "The market could not load. Check the connection and retry."
              : err.message;
          error.hidden = false;
        }
      } finally {
        if (this.active === controller) this.active = null;
        work.hidden = true;
        start.disabled = false;
        if (inspect) inspect.disabled = false;
        network.hidden = !needsPython();
      }
    };
    get("#trials-cancel").onclick = () => this.cancel();
    start.onclick = () =>
      run(async (simulate, signal) => {
        const fresh = await calculate(a, b, this.book, simulate, signal, (n) => {
          meter.value = n;
          status.textContent = n + " / 32 pairs";
        });
        signal.throwIfAborted();
        if (study && !this.options.equal(study, fresh))
          throw new Error(
            "The new results differ from the saved pairs. Reload and check the engine version."
          );
        this.recent = [{ record: fresh, source: "Computed here" }, ...this.recent].slice(0, 6);
        this.show(a, b);
        get("#trials-run").focus({ preventScroll: true });
      });
    if (!study) return;
    const filename =
      "fba-study-" + study.pairs[0].a.id.slice(0, 6) + "-" + study.pairs[0].b.id.slice(0, 6);
    get("#trials-json").onclick = () =>
      download(filename + ".json", JSON.stringify(study, null, 2) + "\n", "application/json");
    get("#trials-csv").onclick = () => download(filename + ".csv", studyCsv(study), "text/csv");
    const choice = get("#seed-choice");
    const select = (i) => {
      const p = study.pairs[i];
      choice.value = String(i);
      node
        .querySelectorAll("[data-seed]")
        .forEach((bar, j) => bar.setAttribute("aria-pressed", i === j));
      get("#seed-info").textContent =
        `A ${money(p.a.cash)}  ·  B ${money(p.b.cash)}  ·  ${signed(p.a.cash - p.b.cash)}`;
    };
    select(0);
    choice.onchange = () => select(Number(choice.value));
    node.querySelectorAll("[data-seed]").forEach((bar, i) => (bar.onclick = () => select(i)));
    inspect.onclick = () =>
      run(async (simulate, signal) => {
        const row = study.pairs[Number(choice.value)];
        const sides = [];
        for (const key of ["a", "b"]) {
          signal.throwIfAborted();
          const result = validate(
            await simulate({ ...study[key], seed: row.seed }, signal),
            this.book
          );
          if (
            result.config.seed !== row.seed ||
            !same(result.config, study[key]) ||
            result.offers_id !== row.offers_id ||
            result.days.at(-1).offers !== row.offers ||
            !this.options.equal(endpoint(result), row[key])
          )
            throw new Error("The selected seed did not reproduce. Check the market version.");
          sides.push(result);
        }
        signal.throwIfAborted();
        openPair(...sides);
      });
  }
}
