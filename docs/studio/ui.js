import {
  change,
  count,
  delta,
  eventDays,
  eventsAt,
  fmt,
  metrics,
  money,
  now,
  percent,
  rate,
  series,
  signed,
} from "./data.js";
import { spark } from "./chart.js";

export const $ = (id) => document.getElementById(id);
const paths = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  compare: "M4 20h16M6 16V9m6 7V3m6 13v-5",
  archive: "M3 4h18v5H3zM5 9v11h14V9m-9 4h4",
  moon: "M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z",
  sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0m-13-3a3 3 0 1 1 4.5 2.6c-1 .6-1.5 1-1.5 2.4m0 3h.01",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  upload: "M12 16V4m-5 5 5-5 5 5M4 15v5h16v-5",
  sliders:
    "M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0m6 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0",
  back: "M5 5v14m13-14L8 12l10 7z",
  next: "M19 5v14M6 5l10 7-10 7z",
  play: "M6 4l13 8-13 8z",
  pause: "M6 5h3v14H6zM15 5h3v14h-3z",
  right: "M9 5l7 7-7 7",
  close: "M6 6l12 12M18 6 6 18",
  swap: "M3 8h17l-4-4M21 16H4l4 4",
  plus: "M12 4v16M4 12h16",
  trend: "M3 18l7-7 4 4 7-9m-6 0h6v6",
  box: "M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5",
  check: "M4 12l5 5L20 6",
  copy: "M9 9h11v11H9zM15 6V4H4v11h2",
  file: "M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h6",
  trash: "M3 6h18m-16 0 1 15h12l1-15M9 6V3h6v3m-5 4v7m4-7v7",
};
export const icon = (id) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24" fill="${["play", "pause"].includes(id) ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[id]}"/></svg>`;

export function productArt(sku) {
  const items = {
    "TM-01": `<rect width="44" height="44" rx="9" fill="#dcefe8"/><path fill="#2c7769" d="M13 10h18l-2 25H15z"/><path fill="#60a894" d="M14 10h10l-1 25h-7z"/><path fill="#193f3a" d="M12 9h20v4H12zM15 7h13v3H15z"/><path fill="#fff" opacity=".23" d="M16 14h3l1 16h-3z"/><path fill="#e6f6eb" d="M15 20h15l-.4 5H15.4z"/>`,
    "NB-02": `<rect width="44" height="44" rx="9" fill="#f7e9d8"/><g transform="rotate(-11 22 22)"><rect x="11" y="8" width="22" height="29" rx="3" fill="#845431"/><rect x="12" y="9" width="20" height="26" rx="2" fill="#fff6e7"/><rect x="11" y="7" width="22" height="26" rx="2" fill="#d88c45"/><path fill="#a85b2c" d="M13 7h2v26h-2zM28 7h2v26h-2z"/><path fill="#f7e9d8" d="M17 13h9v5h-9z"/></g>`,
    "DL-03": `<rect width="44" height="44" rx="9" fill="#e7eaf7"/><path d="M22 33 12 18 26 10" fill="none" stroke="#474f77" stroke-width="2.6"/><circle cx="12" cy="18" r="2.6" fill="#6979af"/><circle cx="30" cy="19" r="4" fill="#ffdb81"/><path d="M22 13a6 6 0 0 1 10-3l5 6-15 7z" fill="#6475ae"/><path fill="#414f81" d="M12 36q0-6 10-6t10 6z"/><path stroke="#8e9bd4" stroke-width="1.5" d="m22 23 15-7"/>`,
  };
  return `<svg aria-hidden="true" class="art" viewBox="0 0 44 44">${items[sku]}</svg>`;
}
export function metricPanel(r, day, selected) {
  const d = now(r, day);
  const caption = {
    cash: signed(d.cash - r.config.cash * 100) + " since start",
    revenue: count(d.units) + " units sold",
    fill: count(d.filled) + " of " + count(d.offers) + " orders",
    stock: "Units across 3 products",
  };
  return Object.entries(metrics)
    .map(([key, title]) => {
      const values = series(r, key);
      return `<button data-metric="${key}" aria-pressed="${key === selected}">
      <span class="label">${title}</span><b>${fmt(key, values[day - 1])}</b>
      <small>${caption[key]}</small>${spark(values, day)}</button>`;
    })
    .join("");
}
export const definition = (key, value, cls = "") =>
  `<div class="kv ${cls}"><dt>${key}</dt><dd>${value}</dd></div>`;
export function dailyPanel(r, day) {
  const p = delta(r, day);
  const a = rate(p.filled, p.offers) || 0;
  const b = rate(p.filled + p.price, p.offers) || 0;
  const net = p.revenue - p.spent;
  return `<div class="day-order"><div class="ring" style="--a:${a}%;--b:${b}%"><div>
    <strong>${count(p.offers)}</strong><small>orders</small></div></div>
    <dl class="outcomes">
    ${definition('<span class="dot"></span>Filled', count(p.filled))}
    ${definition('<span class="dot alt"></span>Over budget', count(p.price))}
    ${definition('<span class="dot gray"></span>Out of stock', count(p.stockouts))}
    </dl></div>
    <dl class="ledger">
    ${definition("Sales revenue", money(p.revenue))}
    ${definition("Restocking", money(-p.spent || 0))}
    ${definition("Net cash flow", signed(net), "net " + (net < 0 ? "negative" : "positive"))}
    </dl>
    <button class="link activity-open" data-detail="day">Inspect day ${day} ${icon("right")}</button>`;
}
export function productPanel(book, r, day) {
  const rows = now(r, day)
    .products.map((p, i) => {
      const item = book.catalog[i];
      const relative = change(r, p, item);
      const stock = Math.min(100, (p.stock / Math.max(r.config.stock_days, 3) / item.demand) * 100);
      return `<tr><th scope="row"><button class="product-name" data-item="${i}">${productArt(p.sku)}<span>${item.name}<small>${p.sku}</small></span></button></th>
      <td>${money(p.ask)}<small>${relative.pct ? signed(relative.pct, count) + "%" : "List"}</small></td>
      <td class="optional">${p.filled} / ${p.offers}</td>
      <td class="optional">${count(p.units)}</td>
      <td><span class="stock ${p.stock < item.demand ? "low" : ""}"><span><i style="width:${stock}%"></i></span>${count(p.stock)}</span></td>
      <td>${money(p.revenue)}</td>
      <td class="peek"><button class="icon" data-item="${i}" aria-label="Inspect ${item.name}">${icon("right")}</button></td></tr>`;
    })
    .join("");
  return `<table><thead><tr><th>Product</th><th>Price</th><th class="optional">Filled</th><th class="optional">Units sold</th><th>In stock</th><th>Revenue</th><th class="peek"></th></tr></thead><tbody>${rows}</tbody></table>`;
}
export function eventPanel(book, r, day) {
  const list = eventDays(r);
  if (!list.length)
    return '<p class="empty">Demand varies with each draw. This scenario has no scheduled shocks.</p>';
  const first = Math.max(0, Math.min(list.length - 3, list.filter((e) => e.day <= day).length - 2));
  return list
    .slice(first, first + 3)
    .map((d) => {
      const item = book.catalog.find((i) => i.sku === d.event);
      return `<button class="event" data-day="${d.day}" aria-current="${d.day === day}">
      <span class="badge">${icon(r.config.scenario === "supply" ? "box" : "trend")}</span>
      <span><b>${item.name}</b><small>${r.config.scenario === "supply" ? "Restock cost +60%" : "Demand multiplier 2.5×"}</small></span>
      <em>Day ${d.day}</em>${icon("right")}</button>`;
    })
    .join("");
}
export function inspection(book, r, day, index) {
  const p = now(r, day).products[index],
    info = book.catalog[index];
  const effect = eventsAt(r, day).find((e) => e.event === p.sku);
  const skipped =
    p.requested && !p.received ? "The order exceeded available cash, so the purchase was skipped." : "";
  const active = effect && (r.config.scenario === "supply" || day > effect.day);
  return `<div class="inspect-product">${productArt(p.sku)}<div><strong>${info.name}</strong><small>${p.sku} · Day ${day}</small></div></div>
    <p>${change(r, p, info).text}. ${active ? (r.config.scenario === "supply" ? "The supply shock raised restock costs by 60%." : "The demand multiplier is 2.5×.") : ""} ${skipped}</p>
    <dl>${definition("List price", money(info.reference))}${definition("Selling price", money(p.ask))}
    ${definition("Filled / offered", p.filled + " / " + p.offers)}
    ${definition("Above customer budget", p.price)}${definition("Insufficient stock", p.stockouts)}</dl>
    <h3>Inventory</h3><dl>${definition("Opening stock", p.opening)}
    ${definition("Restocked", p.received + " of " + p.requested + " requested")}
    ${definition("Units sold", p.units)}${definition("Closing stock", p.stock, "total")}</dl>
    <h3>Cash flow</h3><dl>${definition("Revenue", money(p.revenue))}
    ${definition("Restock cost per unit", money(p.cost))}
    ${definition("Inventory purchased", money(p.spent))}
    ${definition("Net cash flow", signed(p.revenue - p.spent), "total")}</dl>`;
}
