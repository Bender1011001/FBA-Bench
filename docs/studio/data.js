// Studio's replay format uses integer cents on disk and dollars only for display.
export const scenarios = { surge: "Demand surge", steady: "Steady demand", supply: "Supply shock" };
export const policies = { adaptive: "Adaptive", match: "List price", discount: "Discount" };
export const bases = { fixed: "Fixed market", seller: "Seller-relative market" };
export const metrics = {
  cash: "Cash balance",
  revenue: "Revenue",
  fill: "Order fill rate",
  stock: "Stock on hand",
};
export const dailyLabels = {
  cash: "Net cash flow",
  revenue: "Daily revenue",
  fill: "Daily fill rate",
  stock: "Stock change",
};
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
export const money = (cents) => usd.format(cents / 100);
export const count = (n) => whole.format(n);
export const shortMoney = (cents) => dollars.format(cents / 100);
export const rate = (a, b) => (b === 0 ? null : (100 * a) / b);
export const percent = (n) => (n === null ? "—" : n.toFixed(1) + "%");
export const signed = (n, fmt = money) => (n > 0 ? "+" : "") + fmt(n);
export const fmt = (metric, n) =>
  n === null ? "—" : metric === "fill" ? percent(n) : metric === "stock" ? count(n) : money(n);
export const name = (r) => scenarios[r.config.scenario] + " · " + policies[r.config.policy];
export const label = (r) => name(r) + " · " + r.id.slice(0, 6);
export const now = (r, day) => r.days[day - 1];
export const initial = (r) => ({
  cash: r.config.cash * 100,
  revenue: 0,
  filled: 0,
  offers: 0,
  price: 0,
  stockouts: 0,
  units: 0,
  spent: 0,
  stock: r.days[0].products.reduce((sum, p) => sum + p.opening, 0),
});
export function delta(r, day) {
  const d = now(r, day);
  const before = day > 1 ? now(r, day - 1) : initial(r);
  return Object.fromEntries(
    Object.keys(before)
      .filter((k) => typeof before[k] === "number")
      .map((k) => [k, d[k] - before[k]])
  );
}
export function series(r, key, scope = "total") {
  return r.days.map((d, i) => {
    const row = scope === "daily" ? delta(r, i + 1) : d;
    return key === "fill" ? rate(row.filled, row.offers) : row[key];
  });
}
export function eventDays(r) {
  return r.days.filter((d) => d.event);
}
export function eventsAt(r, day) {
  return eventDays(r).filter((e) => e.day <= day && day < e.day + 4);
}
export function change(r, product, item) {
  const pct = Math.round((product.ask / item.reference - 1) * 100);
  const extra = r.config.adjustment;
  const policy = r.config.policy;
  let text =
    policy === "match"
      ? "List price"
      : policy === "discount"
        ? "5% below list"
        : product.opening < item.demand
          ? "4% above list for low stock"
          : product.opening >= 4 * item.demand
            ? "4% below list for high stock"
            : "List price for normal stock";
  if (extra !== 0) text += `, adjusted by ${signed(extra, count)} percentage points`;
  return { text, pct };
}

function requireField(ok, message) {
  if (!ok) throw new Error(message);
}
const same = (v, w) => JSON.stringify(v) === JSON.stringify(w);
const known = (set, key) => typeof key === "string" && Object.hasOwn(set, key);
const validNumber = (n) => Number.isSafeInteger(n) && n >= 0 && n <= 1_000_000_000;
function shape(obj, fields) {
  return (
    obj &&
    typeof obj === "object" &&
    !Array.isArray(obj) &&
    same(Object.keys(obj).sort(), fields.split(" ").sort())
  );
}
const totals = ["revenue", "spent", "units", "offers", "filled", "price", "stockouts"];
export function validate(r, book) {
  const bad = "Choose a Studio replay exported as JSON.";
  requireField(
    shape(r, "id format currency offers_id days config") &&
      r.format === book.format &&
      r.currency === "USD cents" &&
      typeof r.id === "string" &&
      /^[0-9a-f]{12}$/.test(r.id) &&
      typeof r.offers_id === "string" &&
      /^[0-9a-f]{64}$/.test(r.offers_id),
    bad
  );
  const c = r.config;
  requireField(
    shape(c, Object.keys(book.defaults).join(" ")) &&
      known(scenarios, c.scenario) &&
      known(policies, c.policy) &&
      known(bases, c.market),
    "Unrecognized Studio settings."
  );
  for (const [key, [lo, hi]] of Object.entries(book.limits)) {
    requireField(
      Number.isSafeInteger(c[key]) && c[key] >= lo && c[key] <= hi,
      `Check the ${key} setting.`
    );
  }
  requireField(Array.isArray(r.days) && r.days.length === c.days, "Day count differs from settings.");
  const sums = Object.fromEntries(totals.map((k) => [k, 0]));
  const stock = book.catalog.map((item) => 3 * item.demand);
  for (const [i, d] of r.days.entries()) {
    const reason = `Check day ${i + 1}. Orders, cash or inventory do not balance.`;
    requireField(
      shape(d, "day cash stock event products " + totals.join(" ")) &&
        d.day === i + 1 &&
        Array.isArray(d.products) &&
        d.products.length === book.catalog.length &&
        (c.scenario !== "steady" && d.day % 10 === 6
          ? book.catalog.some((item) => item.sku === d.event)
          : d.event === null),
      reason
    );
    for (const [j, p] of d.products.entries()) {
      requireField(
        shape(p, "sku ask cost opening requested received stock " + totals.join(" ")) &&
          p.sku === book.catalog[j].sku &&
          Object.entries(p).every(([k, v]) => k === "sku" || validNumber(v)),
        reason
      );
      requireField(
        p.ask > 0 &&
          p.cost > 0 &&
          p.opening === stock[j] &&
          p.stock === p.opening + p.received - p.units &&
          (p.received === 0 || p.received === p.requested) &&
          p.spent === p.cost * p.received &&
          p.revenue === p.ask * p.units &&
          p.offers === p.filled + p.price + p.stockouts &&
          p.units >= p.filled &&
          p.units <= p.filled * 2,
        reason
      );
      stock[j] = p.stock;
      for (const key of totals) sums[key] += p[key];
    }
    requireField(
      totals.every((k) => validNumber(d[k]) && sums[k] === d[k]) &&
        d.stock === stock.reduce((a, b) => a + b, 0) &&
        validNumber(d.cash) &&
        d.cash === c.cash * 100 + sums.revenue - sums.spent,
      reason
    );
  }
  return r;
}
export function csv(r) {
  const fields = [
    "day",
    "cash",
    "revenue",
    "spent",
    "stock",
    "units",
    "offers",
    "filled",
    "price",
    "stockouts",
    "event",
  ];
  const labels = [
    "day",
    "cash_cents",
    "cumulative_revenue_cents",
    "cumulative_purchases_cents",
    "units_in_stock",
    "cumulative_units_sold",
    "cumulative_offers",
    "cumulative_filled",
    "cumulative_over_budget",
    "cumulative_stockouts",
    "event_sku",
  ];
  return (
    [labels.join(","), ...r.days.map((d) => fields.map((k) => d[k] ?? "").join(","))].join("\r\n") +
    "\r\n"
  );
}
