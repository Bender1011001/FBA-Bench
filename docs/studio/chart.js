import { count, fmt, shortMoney } from "./data.js";

function path(values, x, y) {
  let start = true;
  return values
    .map((v, i) => {
      if (v === null) {
        start = true;
        return "";
      }
      const point = (start ? "M" : "L") + x(i).toFixed(2) + " " + y(v).toFixed(2);
      start = false;
      return point;
    })
    .join(" ");
}

export function spark(values, current) {
  const a = values.filter((v) => v !== null);
  if (!a.length) return "";
  const low = Math.min(...a),
    high = Math.max(...a);
  const x = (i) => 2 + (62 * i) / (values.length - 1);
  const y = (v) => (high === low ? 14 : 25 - (22 * (v - low)) / (high - low));
  const d = path(values, x, y);
  const part = path(values.slice(0, current), x, y);
  return `<svg class="spark" aria-hidden="true" viewBox="0 0 66 28" fill="none">
    <path d="${d}" stroke="currentColor" stroke-opacity=".23" stroke-width="1.6" stroke-linejoin="round"/>
    <path d="${part}" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>
  </svg>`;
}
function scale(min, max, percent) {
  if (percent) return [0, 25, 50, 75, 100];
  const range = max - min;
  const raw = (range || Math.max(1, Math.abs(max) * 0.1)) / 4;
  const base = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = Math.max(
    1,
    [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((a) => base * a).find((a) => a >= raw) || base * 10
  );
  const first = Math.floor(min / step);
  const last = Math.max(first + 1, Math.ceil(max / step));
  return Array.from({ length: last - first + 1 }, (_, i) => Math.round((first + i) * step));
}
function formatAxis(metric, n, spacing) {
  if (metric === "fill") return n + "%";
  if (metric === "stock") return count(n);
  if (spacing < 100) return fmt(metric, n);
  if (Math.abs(n) >= 100000000 && spacing >= 1000000)
    return (n < 0 ? "−" : "") + "$" + Number((Math.abs(n) / 100000000).toFixed(2)) + "m";
  if (Math.abs(n) >= 100000 && spacing >= 10000) {
    return (n < 0 ? "−" : "") + "$" + Number((Math.abs(n) / 100000).toFixed(1)) + "k";
  }
  return shortMoney(n);
}
function ticks(length, max) {
  const step = Math.max(2, Math.ceil(length / max));
  const values = [1];
  for (let k = step; k <= length - step * 0.6; k += step) if (k > 1) values.push(k);
  values.push(length);
  return values;
}

export function draw(box, { a, b = null, day, metric, labels, markers = [], onSelect, description }) {
  const width = Math.max(210, Math.floor(box.getBoundingClientRect().width));
  const height = Math.max(160, box.clientHeight);
  const values = [...a, ...(b || [])].filter((v) => v !== null);
  const axis = scale(Math.min(0, ...values), Math.max(0, ...values), metric === "fill");
  const leftLabels = axis.map((v) => formatAxis(metric, v, axis[1] - axis[0]));
  const left = Math.max(32, ...leftLabels.map((s) => s.length * 7 + 10));
  const right = width - 17,
    bottom = height - 27,
    top = 15;
  const last = axis.at(-1),
    first = axis[0];
  const x = (i) => left + ((right - left) * i) / (a.length - 1);
  const y = (v) => bottom - ((bottom - top) * (v - first)) / (last - first);
  const point = (i) => x(i).toFixed(2);
  const horizontal = axis
    .map(
      (
        v,
        i
      ) => `<line class="gridline ${v === 0 ? "origin" : ""}" x1="${left}" x2="${right}" y1="${y(v)}" y2="${y(v)}"/>
    <text x="${left - 11}" y="${y(v) + 4}" text-anchor="end">${leftLabels[i]}</text>`
    )
    .join("");
  const days = ticks(a.length, Math.max(3, Math.min(10, Math.floor((right - left) / 66))));
  const vertical = days
    .map(
      (d) =>
        `<text x="${point(d - 1)}" text-anchor="middle" y="${height - 5}">${d === 1 ? "Day 1" : d}</text>`
    )
    .join("");
  const eventLines = markers
    .filter((d) => d <= a.length)
    .map(
      (d) => `<g class="marker" opacity="${d <= day ? 1 : 0.42}">
    <path d="M${point(d - 1)} ${top + 7}V${bottom}" stroke="currentColor" stroke-dasharray="3 4" opacity=".52"/>
    <path d="M${point(d - 1)} ${top - 3}l5 5-5 5-5-5z" fill="currentColor" stroke="var(--panel)" stroke-width="1.5"/></g>`
    )
    .join("");
  const line = path(a, x, y),
    split = x(day - 1);
  const prefix = box.id;
  const highlight = (row, index, second = false) =>
    row[index] === null
      ? ""
      : `<circle cx="${point(index)}" cy="${y(row[index])}" r="4.8" fill="var(--${second ? "orange" : "green"})" stroke="var(--panel)" stroke-width="2.5"/>`;
  const lines = `<path d="${line}" class="curve"/>
    ${b ? `<path d="${path(b, x, y)}" class="curve compare-line"/>` : ""}`;
  const area =
    !b && a.every((v) => v !== null)
      ? `<path fill="url(#${prefix}-fill)" d="${line}L${right} ${y(0)}H${left}Z"/>`
      : "";
  box.innerHTML = `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${description}">
    <defs>
      <linearGradient id="${prefix}-fill" x2="0" y2="1"><stop offset="0%" stop-color="var(--green)" stop-opacity=".23"/>
      <stop offset="100%" stop-color="var(--green)" stop-opacity=".012"/></linearGradient>
      <clipPath id="${prefix}-shown"><rect width="${split + 1}" height="${height}"/></clipPath>
    </defs>
    ${horizontal}${vertical}${eventLines}
    ${day < a.length ? `<g opacity=".22">${lines}</g>` : ""}
    <g clip-path="url(#${prefix}-shown)">${area}${lines}</g>
    ${day < a.length ? `<line x1="${split}" x2="${split}" y1="${top}" y2="${bottom}" stroke="var(--green)" stroke-width="1.1" opacity=".63"/>` : ""}
    ${highlight(a, day - 1)}${b ? highlight(b, day - 1, true) : ""}
    <g class="cursor"></g></svg><div class="tip" hidden></div>`;
  const tooltip = box.querySelector(".tip");
  const cursor = box.querySelector(".cursor");
  function position(e) {
    const px = e.clientX - box.getBoundingClientRect().left;
    return Math.min(
      a.length - 1,
      Math.max(0, Math.round(((px - left) * (a.length - 1)) / (right - left)))
    );
  }
  function show(i) {
    const px = x(i);
    tooltip.innerHTML =
      `<strong>Day ${i + 1}</strong>${markers.includes(i + 1) ? " · Market event" : ""}` +
      [a, b]
        .filter(Boolean)
        .map((v, j) => `<div><span>${labels[j]}</span><b>${fmt(metric, v[i])}</b></div>`)
        .join("");
    cursor.innerHTML = `<path d="M${px} ${top}V${bottom}" stroke="var(--muted)" opacity=".6" stroke-dasharray="3 3"/>
      ${highlight(a, i)}${b ? highlight(b, i, true) : ""}`;
    tooltip.hidden = false;
    const w = tooltip.offsetWidth;
    tooltip.style.left =
      Math.max(0, Math.min(width - w, px < width * 0.55 ? px + 13 : px - w - 13)) + "px";
    tooltip.style.top =
      ((a[i] === null ? top : y(a[i])) < height / 2 ? bottom - tooltip.offsetHeight - 7 : top + 5) +
      "px";
  }
  function clear() {
    tooltip.hidden = true;
    cursor.replaceChildren();
  }
  box.onpointermove = (e) => {
    if (e.pointerType !== "touch") show(position(e));
  };
  box.onpointerleave = clear;
  box.onclick = (e) => {
    const i = position(e);
    if (onSelect) onSelect(i + 1);
    else show(i);
  };
}
