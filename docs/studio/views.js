import {
  bases,
  count,
  delta,
  fmt,
  money,
  name,
  now,
  percent,
  policies,
  rate,
  scenarios,
  signed,
} from "./data.js";
import { definition, icon, productArt } from "./ui.js";

const options = (obj, selected) =>
  Object.entries(obj)
    .map(([k, v]) => `<option value="${k}" ${selected === k ? "selected" : ""}>${v}</option>`)
    .join("");

export function setupPanel(r, book) {
  const c = r.config;
  const number = (key, title, help) => {
    const [min, max] = book.limits[key];
    return `<label>${title}<input name="${key}" type="number" value="${c[key]}" min="${min}" max="${max}" step="1" required><small>${help}</small></label>`;
  };
  return `<form id="run-form">
    <fieldset id="run-options" aria-label="Market settings">
    <div class="run-intro"><span>Start with run <b>${r.id.slice(0, 6)}</b></span>
    <button type="button" class="link" id="example">Use example settings</button></div>
    <label>Market scenario<select name="scenario">${options(scenarios, c.scenario)}</select></label>
    <p id="scenario-note" class="hint"></p>
    <label>Pricing policy<select name="policy">${options(policies, c.policy)}</select></label>
    <p id="policy-note" class="hint"></p>
    <div class="fields">
      ${number("days", "Days", "7–90 trading days")}
      ${number("seed", "Random seed", "0–2,147,483,647")}
      ${number("cash", "Opening cash ($)", "$100–$1,000,000")}
      ${number("stock_days", "Stock target (days)", "0–14. Use 0 to disable restocking.")}
    </div>
    <label>Customer budgets<select name="market">${options(bases, c.market)}</select></label>
    <p class="hint" id="basis-note"></p>
    <label class="slider">Price adjustment <output id="adjustment-value"></output><input type="range" name="adjustment" min="-15" max="15" value="${c.adjustment}"></label>
    <p class="hint">Add up to 15 percentage points to the policy or subtract up to 15.</p>
    <label class="compare-choice"><input id="compare-new" type="checkbox">Compare with the current run</label>
    </fieldset>
    <div class="run-footer">
    <p id="run-note" aria-live="polite"></p>
    <p id="form-error" role="alert" hidden></p>
    <div class="buttons"><button class="btn" type="button" id="cancel">Cancel</button>
    <button class="btn primary" type="submit"></button></div>
    </div>
  </form>`;
}

export function setupHelp(form) {
  const query = (key) => form.elements.namedItem(key).value;
  form.querySelector("#scenario-note").textContent = {
    surge: "Demand for a randomly selected item jumps 2.5× for three days after each event.",
    supply: "Restocking one item costs 60% more for four days, starting on each event day.",
    steady: "Demand varies each day without scheduled shocks.",
  }[query("scenario")];
  form.querySelector("#policy-note").textContent = {
    adaptive:
      "Charge 4% more below one day of stock and 4% less at four days or more. Otherwise use list price.",
    match: "Keep each product at list price.",
    discount: "Sell every product 5% below list price.",
  }[query("policy")];
  if (form.elements.namedItem("market")) {
    form.querySelector("#basis-note").textContent =
      query("market") === "fixed"
        ? "Draw budgets within 10% of the list price."
        : "Draw budgets within 10% of the seller’s price before today’s decisions.";
    form.elements
      .namedItem("adjustment")
      .style.setProperty("--pct", ((Number(query("adjustment")) + 15) / 30) * 100 + "%");
    form.querySelector("#adjustment-value").value = signed(Number(query("adjustment")), count) + "%";
  }
}

export function guide(local) {
  return `<p>Studio uses the T2 market from FBA-Bench. Three simulated products receive one- or two-unit orders each day. The seller requests every order. A sale needs enough stock and a price within the customer’s budget.</p>
    <h3>Try a different price</h3>
    <p>Open New run, change the price adjustment and select Compare with the current run. The new settings appear as run A. With a fixed market, the same scenario, seed and duration produce the same customer offers.</p>
    ${local ? "<p>The local server runs the market with Python on this computer. Simulations finish before playback. Pausing or moving to a day never changes the result.</p>" : '<p>The nine published examples need no Python download. A custom run loads <a href="https://pyodide.org/en/stable/usage/webworker.html" target="_blank" rel="noopener">Pyodide</a> from jsDelivr (about 6 MB the first time) and runs the same Python code in a browser worker. Studio sends no simulation settings to a server.</p>'}
    <h3>Offline use</h3>
    <p>From the project folder with Python 3.10 or newer, run</p>
    <div class="codebox"><code>python scripts/studio.py --open</code><button class="icon" id="copy" aria-label="Copy command">${icon("copy")}</button></div>
    ${local ? "" : '<p><a href="https://github.com/Bender1011001/FBA-Bench/archive/refs/heads/main.zip" rel="noopener">Download source ZIP</a>. Extract it first. On Windows, double-click FBA-Studio.cmd.</p>'}
    <p><a href="https://github.com/Bender1011001/FBA-Bench" target="_blank" rel="noopener">Open repository ↗</a> · <a href="https://fbabench.com/" target="_blank" rel="noopener">View pricing study ↗</a></p>
    <h3>Reading a replay</h3>
    <p>Select a metric, click the chart or use the day slider. Play advances one day per second at 1× speed. Use the arrow keys to step and the spacebar to pause. Open a product for its price decision and stock movements.</p>
    <p>The main totals cover all days through the selected day. Daily shows changes in cash and stock, daily sales and the share of orders filled that day. A market event appears every ten days from day 6 in the two shock scenarios.</p>
    <h3>Repeat across 32 seeds</h3>
    <p>In Compare, select 32 seeds. Keep the same fixed market, scenario, days and opening cash. Change the policy, stock target or price adjustment. Each bar shows the cash difference for one seed. Select a bar and choose Open pair to inspect the two daily records.</p>
    <h3>What the amounts mean</h3>
    <p>Cash balance equals opening cash plus sales less purchases of new stock. The opening inventory is already on hand and costs nothing in this cash calculation. A change in cash is different from accounting profit.</p>
    <p>Each item starts with three days of nominal orders in units. Stock is ordered when opening units are at most two days of demand or half the target, whichever is lower. A purchase that exceeds the remaining cash is skipped.</p>
    <p>Adaptive, list price and discount are rules. The six archived agent records in the library come from a separate evaluation. There is no live model or paid service connected.</p>
    <h3>Keeping runs</h3><p>Custom and imported runs stay in this browser when storage is available. Use Export to keep a portable copy. You can reopen the JSON in the run library. Imported files are checked for arithmetic consistency only.</p>`;
}

export function summaryPanel(book, r, day) {
  const d = now(r, day),
    m = delta(r, day);
  return `<dl>${definition("Opening cash", money(d.cash - m.cash))}${definition("Sales revenue", money(m.revenue))}
    ${definition("Inventory purchases", money(m.spent))}${definition("Closing cash", money(d.cash), "total")}</dl>
    <h3>Order outcomes</h3>
    <p>${m.filled} of ${m.offers} orders filled, covering ${m.units} units. ${m.price} exceeded the buyer’s budget. ${m.stockouts} could not be filled from stock.</p>
    <div class="item-list">${d.products.map((p, i) => `<button data-item="${i}">${productArt(p.sku)}<span>${book.catalog[i].name}<small>${p.units} sold · ${p.received} restocked</small></span><b>${money(p.revenue)}</b>${icon("right")}</button>`).join("")}</div>`;
}

export function activityPanel(book, r) {
  return `<p>Select a day to inspect its orders, purchases and closing stock.</p><div class="activity">${r.days
    .map((d) => {
      const p = delta(r, d.day);
      const item = d.event && book.catalog.find((x) => x.sku === d.event);
      const received = d.products.reduce((n, q) => n + q.received, 0);
      return `<button data-day="${d.day}"><b>Day ${d.day}</b><span>${p.units} sold · ${received} restocked
      ${item ? `<small>${scenarios[r.config.scenario]} · ${item.name}</small>` : ""}</span>
      <strong>${signed(p.cash)}</strong>${icon("right")}</button>`;
    })
    .join("")}</div>`;
}
function differences(a, b) {
  const changes = [
    ["scenario", "Scenario", (v) => scenarios[v]],
    ["policy", "Pricing", (v) => policies[v]],
    ["market", "Budgets", (v) => bases[v]],
    ["adjustment", "Price adjustment", (v) => signed(v, count) + "%"],
    ["stock_days", "Stock target", (v) => (v === 0 ? "Off" : v + (v === 1 ? " day" : " days"))],
    ["cash", "Opening cash", (v) => money(v * 100)],
    ["seed", "Seed", String],
    ["days", "Duration", (v) => v + " days"],
  ].filter(([key]) => a[key] !== b[key]);
  if (!changes.length) return '<p class="fine">These runs have the same settings.</p>';
  return `<dl class="changes" aria-label="Settings that differ">${changes.map(([k, title, display]) => `<div><dt>${title}</dt><dd><span>${display(a[k])}</span><span>${display(b[k])}</span></dd></div>`).join("")}</dl>`;
}
export function comparison(a, b, days) {
  const x = now(a, days),
    y = now(b, days);
  const row = (title, l, r, type = "stock") => {
    const diff =
      type === "fill"
        ? signed(l - r, (v) => v.toFixed(1)) + " pp"
        : signed(l - r, (n) => fmt(type, n));
    return `<tr><th>${title}</th><td>${fmt(type, l)}</td><td>${fmt(type, r)}</td><td>${diff}</td></tr>`;
  };
  return `${differences(a.config, b.config)}<table><thead><tr><th>Through day ${days}</th><th>Run A</th><th>Run B</th><th>A − B</th></tr></thead>
    <tbody>${row("Cash balance", x.cash, y.cash, "cash")}
    ${row("Cash change", x.cash - a.config.cash * 100, y.cash - b.config.cash * 100, "cash")}
    ${row("Revenue", x.revenue, y.revenue, "revenue")}
    ${row("Stock purchases", x.spent, y.spent, "cash")}
    ${row("Orders filled", x.filled, y.filled)}
    ${row("Fill rate", rate(x.filled, x.offers), rate(y.filled, y.offers), "fill")}
    ${row("Units sold", x.units, y.units)}${row("In stock", x.stock, y.stock)}</tbody></table>
    <p class="fine">Fill rate differences are in percentage points (pp). Both runs are shown through the last day they share.</p>`;
}

export function runsTable(runs, source) {
  return `<div class="table-scroll"><table><thead><tr><th>Scenario</th><th>Policy</th><th>Seed</th><th>Days</th><th>Closing cash</th><th>Fill rate</th><th>Actions</th></tr></thead><tbody>
    ${runs
      .map((r) => {
        const c = r.config,
          d = r.days.at(-1);
        return `<tr><th><button class="link" data-open="${r.id}">${scenarios[c.scenario]}</button><small>${source(r)} · ${r.id.slice(0, 6)}</small></th>
        <td>${policies[c.policy]}<small>${bases[c.market]}</small></td><td>${c.seed}</td><td>${c.days}</td>
        <td>${money(d.cash)}</td><td>${percent(rate(d.filled, d.offers))}</td>
        <td><div class="row-actions"><button class="btn small" data-open="${r.id}">Open</button>
        <button class="icon" data-compare="${r.id}" aria-label="Compare ${name(r)}" title="Compare">${icon("compare")}</button>
        ${source(r) !== "Published" ? `<button class="icon" data-remove="${r.id}" aria-label="Remove ${name(r)} from this browser" title="Remove from this browser">${icon("trash")}</button>` : ""}</div></td></tr>`;
      })
      .join("")}
    </tbody></table></div>`;
}

export function archiveTable(records) {
  const states = {
    no_recorded_errors: "No errors recorded",
    missing_output: "Missing output",
    recorded_errors: "Errors recorded",
  };
  return `<div class="table-scroll"><table><thead><tr><th>Model</th><th>Recorded status</th><th>Run IDs</th></tr></thead><tbody>
    ${records.map((r) => `<tr><th>${r.model}</th><td>${states[r.status]}</td><td>${r.same_run_id ? "Match" : "Differ"}</td></tr>`).join("")}
    </tbody></table></div>`;
}
export function settingsPanel(r) {
  const c = r.config;
  return `<p>Run ${r.id}</p><dl>
    ${definition("Scenario", scenarios[c.scenario])}
    ${definition("Pricing policy", policies[c.policy])}
    ${definition("Market", bases[c.market])}
    ${definition("Days", c.days)}
    ${definition("Seed", c.seed)}
    ${definition("Opening cash", money(c.cash * 100))}
    ${definition("Price adjustment", signed(c.adjustment, count) + " pp")}
    ${definition("Stock target", c.stock_days ? c.stock_days + " days" : "No restocking")}
    </dl><p class="fine">The adjustment is in percentage points relative to list price. To reproduce this run, export its settings and pass the JSON file to the local engine.</p>
    <div class="buttons"><button class="btn" data-export="settings">${icon("download")}Export settings</button></div>`;
}
export function exportPanel(r) {
  return `<p>${name(r)} · Seed ${r.config.seed} · All ${r.days.length} days</p>
    <div class="item-list">
      <button data-export="json">${icon("archive")}<span>Full replay<small>JSON · Reopen from the run library</small></span>${icon("download")}</button>
      <button data-export="csv">${icon("file")}<span>Daily balances and totals<small>CSV · Money in cents</small></span>${icon("download")}</button>
      <button data-export="settings">${icon("sliders")}<span>Run settings<small>JSON · Reproduce with the local engine</small></span>${icon("download")}</button>
    </div><p class="fine">Run ${r.id}</p>`;
}
