import {
  bases,
  count,
  csv,
  dailyLabels,
  delta,
  eventDays,
  eventsAt,
  fmt,
  label,
  metrics,
  now,
  policies,
  scenarios,
  series,
  validate,
} from "./data.js";
import { draw } from "./chart.js";
import { StudyPanel, checkStudy } from "./trials.js";
import { $, dailyPanel, eventPanel, icon, inspection, metricPanel, productPanel } from "./ui.js";
import {
  settingsPanel,
  activityPanel,
  archiveTable,
  comparison,
  exportPanel,
  guide,
  runsTable,
  setupHelp,
  setupPanel,
  summaryPanel,
} from "./views.js";

const local = document.querySelector('meta[name="studio"]').content === "local";
const shortcuts = ["overview", "compare", "library"];
const storageKey = "fba.studio.runs.v1";
let book,
  custom = [],
  run,
  other,
  day,
  timer,
  noticeTimer;
let view = "overview",
  metric = "cash",
  scope = "total",
  collection = "all";
const runs = () => [...custom.map((entry) => entry.run), ...book.runs];
const find = (id) => runs().find((r) => r.id === id);
const source = (r) => {
  const record = custom.find((entry) => entry.run.id === r.id);
  return record ? (record.imported ? "Imported" : local ? "Local" : "Browser") : "Published";
};
const partner = (r) =>
  runs().find((s) => s.id !== r.id && s.offers_id === r.offers_id && s.config.policy === "match") ||
  runs().find((s) => s.id !== r.id && s.offers_id === r.offers_id) ||
  runs().find((s) => s.id !== r.id);
function notify(message) {
  $("notice").textContent = message;
  $("notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    $("notice").hidden = true;
  }, 3400);
}
function getSetting(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function applyTheme(theme) {
  const dark = theme === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").innerHTML = icon(dark ? "sun" : "moon");
  $("theme").setAttribute("aria-label", dark ? "Use light theme" : "Use dark theme");
}
function loadSaved() {
  try {
    const records = JSON.parse(getSetting(storageKey) || "[]");
    if (!Array.isArray(records)) throw new Error();
    const ids = new Set(book.runs.map((r) => r.id));
    for (const entry of records) {
      const saved = validate(entry.run, book);
      if (!ids.has(saved.id)) {
        custom.push({ run: saved, imported: entry.imported !== false });
        ids.add(saved.id);
      }
    }
  } catch {
    notify("Some saved runs could not be read. Published runs are still available.");
  }
}
function persist() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(custom));
  } catch {
    notify("Browser storage is full or disabled. Export the replay to keep a copy.");
  }
}
function store(result, imported) {
  const r = validate(result, book);
  const present = find(r.id);
  if (present) {
    if (
      present.offers_id !== r.offers_id ||
      !equalRecord(present.days, r.days) ||
      !equalRecord(present.config, r.config)
    ) {
      throw new Error("A different run already uses this ID. Check the file.");
    }
    return present;
  }
  custom.unshift({ run: r, imported });
  persist();
  return r;
}
function equalRecord(a, b) {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== "object" || typeof b !== "object") return false;
  return (
    Object.keys(a).length === Object.keys(b).length &&
    Object.keys(a).every((k) => equalRecord(a[k], b[k]))
  );
}
function openDialog(title, content) {
  pause();
  $("dialog-title").textContent = title;
  $("body").innerHTML = content;
  if (!$("dialog").open) $("dialog").showModal();
  $("body").scrollTop = 0;
  $("close").focus({ preventScroll: true });
}
function close() {
  $("dialog").close();
}
function showGuide() {
  openDialog("Studio guide", guide(local));
}
async function localSimulation(settings, signal) {
  const response = await fetch("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
    signal,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Run failed. Check the local server.");
  return result;
}

let readyInBrowser = false;
let trials;
async function compute(config, signal, progress) {
  if (local) return localSimulation(config, signal);
  progress("Preparing the browser engine…");
  try {
    const { runInBrowser } = await import("./web-sim.js");
    const result = await runInBrowser(config, book.runs[0], signal, progress);
    readyInBrowser = true;
    return result;
  } catch (error) {
    readyInBrowser = false;
    throw error;
  }
}
function setup() {
  trials.cancel();
  const original = run;
  openDialog("New simulation", setupPanel(original, book));
  const form = $("run-form");
  const options = $("run-options");
  const compare = $("compare-new");
  const note = $("run-note");
  const submit = form.querySelector('[type="submit"]');
  const error = $("form-error");
  const controller = new AbortController();
  $("dialog").addEventListener("close", () => controller.abort(), { once: true });
  const progress = (message) => {
    note.textContent = message;
  };
  function settings() {
    const fields = Object.fromEntries(new FormData(form));
    for (const key of Object.keys(book.limits)) fields[key] = Number(fields[key]);
    return fields;
  }
  const example = (cfg) => !local && book.runs.find((r) => equalRecord(r.config, cfg));
  function update() {
    setupHelp(form);
    const config = settings();
    const published = example(config);
    compare.disabled = equalRecord(config, original.config);
    $("example").disabled = book.runs.some((r) => equalRecord(r.config, config));
    error.hidden = true;
    submit.innerHTML = icon("play") + (published ? "Open example" : "Run simulation");
    progress(
      local
        ? "Runs on this computer with the local T2 engine."
        : published
          ? "Published settings · Opens instantly, no Python download."
          : readyInBrowser
            ? "Runs in this tab. Settings stay in your browser."
            : "Custom runs use Python in this tab. The first run downloads about 6 MB from jsDelivr."
    );
  }
  compare.checked = view === "compare";
  $("example").onclick = () => {
    for (const [key, value] of Object.entries(book.defaults)) {
      if (key !== "scenario" && key !== "policy") form.elements.namedItem(key).value = value;
    }
    update();
  };
  form.oninput = update;
  update();
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    const config = settings();
    const paired = compare.checked && !compare.disabled;
    const { signal } = controller;
    const previous = example(config);
    error.hidden = true;
    options.disabled = submit.disabled = true;
    submit.textContent = "Running…";
    note.setAttribute("aria-busy", "true");
    try {
      let selected = previous;
      if (!selected) {
        const result = await compute(config, signal, progress);
        if (signal.aborted || !form.isConnected || !$("dialog").open) return;
        if (!equalRecord(config, result.config))
          throw new Error("Run settings differ from the request. Reload Studio.");
        selected = store(result, false);
      }
      loadRun(selected, paired ? original : null);
      if (!previous)
        notify(
          paired
            ? "New run A is shown against the previous run B."
            : "Simulation complete. Use Play to review it."
        );
    } catch (err) {
      if (signal.aborted || !form.isConnected || !$("dialog").open) return;
      readyInBrowser = false;
      submit.disabled = options.disabled = false;
      note.removeAttribute("aria-busy");
      update();
      error.textContent =
        err instanceof TypeError
          ? "The simulation service could not load. Check your connection or open a published example."
          : err.message;
      error.hidden = false;
    }
  };
}

function exportRun(kind) {
  const data =
    kind === "csv"
      ? csv(run)
      : JSON.stringify(kind === "settings" ? run.config : run, null, 2) + "\n";
  download(
    `fba-${run.id}${kind === "settings" ? "-settings" : ""}.${kind === "csv" ? "csv" : "json"}`,
    data,
    kind === "csv" ? "text/csv" : "application/json"
  );
  close();
}
function download(filename, data, type) {
  const blob = new Blob([data], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
function setPlayback() {
  const action = timer ? "Pause" : day === run.days.length ? "Play from first day" : "Play";
  $("play").title = action;
  $("play").setAttribute("aria-label", action);
  $("play").innerHTML = icon(timer ? "pause" : "play");
}
function pause() {
  clearInterval(timer);
  timer = null;
  if (run) setPlayback();
}
function play() {
  if (timer) return pause();
  if (day === run.days.length) day = 1;
  timer = setInterval(
    () => {
      day = Math.min(day + 1, run.days.length);
      if (day === run.days.length) pause();
      renderDay();
    },
    1000 / Number($("speed").value)
  );
  renderDay();
}
function selectDay(n) {
  pause();
  day = Math.min(run.days.length, Math.max(1, n));
  renderDay();
}
function loadRun(r, previous = null) {
  pause();
  close();
  run = r;
  other = previous || partner(r);
  day = run.days.length;
  navigate(previous ? "compare" : "overview");
}
function navigate(tab) {
  if (location.hash === "#" + tab) render();
  else location.hash = tab;
}
function plot() {
  if (view === "overview") {
    const values = series(run, metric, scope);
    const text = (scope === "total" ? metrics : dailyLabels)[metric];
    const markers = eventDays(run).map((d) => d.day);
    $("plot-legend").innerHTML =
      `<span><i class="line"></i>${text}</span>${markers.length ? '<span><i class="diamond"></i>Market event</span>' : ""}`;
    draw($("plot"), {
      a: values,
      day,
      metric,
      labels: [text],
      markers,
      onSelect: selectDay,
      description: `${text}, day ${day} of ${values.length}, ${fmt(metric, values[day - 1])}. Use the slider to explore other days.`,
    });
  } else if (view === "compare") {
    const n = Math.min(run.days.length, other.days.length);
    const key = $("comparison-metric").value;
    const a = series(run, key).slice(0, n),
      b = series(other, key).slice(0, n);
    draw($("compare-plot"), {
      a,
      b,
      day: n,
      metric: key,
      labels: ["Run A", "Run B"],
      description: `${metrics[key]} through day ${n}. Run A ${fmt(key, a.at(-1))}, run B ${fmt(key, b.at(-1))}.`,
    });
  }
}
function renderDay() {
  const d = now(run, day);
  const focused = document.activeElement?.dataset?.metric;
  $("kpis").innerHTML = metricPanel(run, day, metric);
  if (focused)
    $("kpis")
      .querySelector('[data-metric="' + focused + '"]')
      .focus({ preventScroll: true });
  $("day").max = run.days.length;
  $("day").value = day;
  $("day").style.setProperty("--pct", ((day - 1) / (run.days.length - 1)) * 100 + "%");
  $("day").setAttribute("aria-valuetext", `Day ${day} of ${run.days.length}`);
  $("position").innerHTML = `Day ${day} <span>/ ${run.days.length}</span>`;
  $("day-number").textContent = day;
  $("back").disabled = day === 1;
  $("next").disabled = day === run.days.length;
  const active = eventsAt(run, day).length;
  $("day-status").textContent = d.event
    ? "Event starts"
    : day === run.days.length
      ? "Final day"
      : active
        ? "Event active"
        : "Trading day";
  $("day-status").classList.toggle("alert", !!active);
  $("daily-data").innerHTML = dailyPanel(run, day);
  $("products-context").textContent = `Day ${day} · ${count(delta(run, day).units)} units sold`;
  $("products").innerHTML = productPanel(book, run, day);
  const focusedEvent =
    $("events").contains(document.activeElement) && document.activeElement.dataset.day;
  $("events").innerHTML = eventPanel(book, run, day);
  if (focusedEvent)
    $("events")
      .querySelector('[data-day="' + focusedEvent + '"]')
      ?.focus({ preventScroll: true });
  plot();
  setPlayback();
}
function setPair() {
  const opts = (selected) =>
    runs()
      .map(
        (r) =>
          `<option value="${r.id}" ${selected.id === r.id ? "selected" : ""}>${label(r)}</option>`
      )
      .join("");
  $("run-a").innerHTML = opts(run);
  $("run-b").innerHTML = opts(other);
  const n = Math.min(run.days.length, other.days.length);
  const paired = run.offers_id === other.offers_id;
  const imported = [run, other].some((r) => source(r) === "Imported");
  $("match").textContent = !paired
    ? "Different offer IDs · Compare totals with care"
    : imported
      ? "Same offer ID reported · Includes imported data"
      : "Matched customer offers · Same order IDs, quantities and budgets";
  $("match").className = paired && !imported ? "paired" : "different";
  $("delta").innerHTML = comparison(run, other, n);
  trials.show(run.config, other.config);
  plot();
}
function showLibrary() {
  const archive = collection === "archive";
  $("import").hidden = archive;
  $("runs").innerHTML = archive ? archiveTable(book.records) : runsTable(runs(), source);
  $("library-note").innerHTML = archive
    ? 'February 2026 · Six archived model runs. Missing results are left unscored. <a href="https://fbabench.com/#records" target="_blank" rel="noopener">Inspect the records ↗</a>'
    : "Published runs use seed 42 and a fixed market. Runs you create or import are kept in this browser. Export a replay to keep it separately.";
}
function render() {
  pause();
  view = shortcuts.includes(location.hash.slice(1)) ? location.hash.slice(1) : "overview";
  for (const id of shortcuts) $(id).hidden = view !== id;
  document
    .querySelectorAll("[data-view]")
    .forEach((a) => a.setAttribute("aria-current", view === a.dataset.view ? "page" : "false"));
  $("export").hidden = view !== "overview";
  $("jump-trials").hidden = view !== "compare";
  $("title").textContent =
    view === "overview"
      ? scenarios[run.config.scenario]
      : view === "compare"
        ? "Compare runs"
        : "Run library";
  const c = run.config;
  const price = c.policy === "match" ? policies.match : policies[c.policy] + " pricing";
  const details = [price, bases[c.market], "Seed " + c.seed, c.days + " days"];
  if (c.adjustment) details.push("Price " + (c.adjustment > 0 ? "+" : "") + c.adjustment + "%");
  $("subtitle").textContent =
    view === "overview"
      ? details.join("  ·  ")
      : view === "compare"
        ? "Compare two scenarios or isolate a change in pricing."
        : "Explore store simulations and archived agent results.";
  document.title = $("title").textContent + " · FBA-Bench Studio";
  $("footnote").textContent =
    view === "overview" ? `${source(run)} · Run ${run.id} · USD` : "T2 market · FBA-Bench Studio";
  $("parameters").hidden = view !== "overview";
  if (view === "overview") renderDay();
  if (view === "compare") setPair();
  else trials.cancel();
  if (view === "library") showLibrary();
}

function bind() {
  $("new").onclick = setup;
  $("jump-trials").onclick = () => {
    $("notice").hidden = true;
    $("trials").focus({ preventScroll: true });
    $("trials").scrollIntoView({ block: "start" });
  };
  $("export").onclick = () => openDialog("Export run", exportPanel(run));
  $("mode").onclick = showGuide;
  $("parameters").onclick = () => openDialog("Run settings", settingsPanel(run));
  $("close").onclick = close;
  $("dialog").onclick = (e) => {
    if (e.target === $("dialog")) {
      const b = $("dialog").getBoundingClientRect();
      if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom)
        close();
    }
  };
  $("day").oninput = (e) => selectDay(Number(e.target.value));
  $("back").onclick = () => selectDay(day - 1);
  $("next").onclick = () => selectDay(day + 1);
  $("play").onclick = play;
  $("speed").onchange = () => {
    if (timer) {
      pause();
      play();
    }
  };
  $("comparison-metric").onchange = plot;
  $("run-a").onchange = (e) => {
    const selected = find(e.target.value);
    if (selected === other) other = run;
    run = selected;
    day = run.days.length;
    setPair();
  };
  $("run-b").onchange = (e) => {
    const selected = find(e.target.value);
    if (selected === run) {
      run = other;
      day = run.days.length;
    }
    other = selected;
    setPair();
  };
  $("swap").onclick = () => {
    [run, other] = [other, run];
    day = run.days.length;
    setPair();
  };
  $("import").onclick = () => $("file").click();
  $("file").onchange = async () => {
    const file = $("file").files[0];
    if (!file) return;
    try {
      if (file.size > 2 * 1024 * 1024) throw new Error("Choose a replay smaller than 2 MB.");
      loadRun(store(JSON.parse(await file.text()), true));
      notify("Replay opened. Daily cash, stock and order totals balance.");
    } catch (e) {
      notify(e instanceof SyntaxError ? "Choose a valid JSON replay." : e.message);
    } finally {
      $("file").value = "";
    }
  };
  $("all-events").onclick = () => openDialog("Daily activity", activityPanel(book, run));
  document.addEventListener("click", async (e) => {
    const button = e.target.closest("button");
    if (!button || button.disabled) return;
    const v = button.dataset;
    if ("help" in v) showGuide();
    if (v.metric) {
      metric = v.metric;
      renderDay();
    }
    if (v.scope || v.group) {
      for (const child of button.parentElement.children)
        child.setAttribute("aria-pressed", child === button);
      if (v.scope) {
        scope = v.scope;
        plot();
      } else {
        collection = v.group;
        showLibrary();
      }
    }
    if (v.item !== undefined)
      openDialog("Product details", inspection(book, run, day, Number(v.item)));
    if (v.detail) openDialog("Day " + day, summaryPanel(book, run, day));
    if (v.day) {
      close();
      selectDay(Number(v.day));
      if (innerWidth < 850) $("plot").scrollIntoView({ block: "center" });
    }
    if (v.open) loadRun(find(v.open));
    if (v.compare) {
      other = find(v.compare);
      if (other === run) other = partner(run);
      navigate("compare");
    }
    if (v.remove)
      openDialog(
        "Remove saved run?",
        `<p>Remove ${label(find(v.remove))} from this browser? Downloaded files will be kept.</p>
      <div class="buttons"><button id="cancel" class="btn">Cancel</button><button data-confirm="${v.remove}" class="btn primary">Remove</button></div>`
      );
    if (v.confirm) {
      custom = custom.filter((entry) => entry.run.id !== v.confirm);
      if (run.id === v.confirm) {
        run = book.runs[0];
        day = run.days.length;
      }
      if (other.id === v.confirm || other === run) other = partner(run);
      close();
      persist();
      showLibrary();
    }
    if (v.export) exportRun(v.export);
    if (button.id === "cancel") close();
    if (button.id === "copy") {
      try {
        await navigator.clipboard.writeText("python scripts/studio.py --open");
        button.innerHTML = icon("check");
        button.setAttribute("aria-label", "Copied");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(document.querySelector(".codebox code"));
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
      }
    }
  });
  document.addEventListener("keydown", (e) => {
    if (
      view !== "overview" ||
      $("dialog").open ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey ||
      e.target.closest("input,select,button,a,textarea,[contenteditable]")
    )
      return;
    if (e.key === " ") {
      e.preventDefault();
      play();
    }
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      selectDay(day - 1);
    }
    if (e.key === "ArrowRight") {
      e.preventDefault();
      selectDay(day + 1);
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) pause();
  });
  window.onhashchange = () => {
    close();
    render();
    window.scrollTo(0, 0);
  };
  const resize = new ResizeObserver((entries) => {
    if (entries.some((e) => e.contentRect.width)) plot();
  });
  resize.observe($("plot"));
  resize.observe($("compare-plot"));
}
async function start() {
  document.querySelectorAll("[data-icon]").forEach((el) => {
    el.outerHTML = icon(el.dataset.icon);
  });
  applyTheme(getSetting("fba.theme"));
  $("theme").onclick = () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    try {
      localStorage.setItem("fba.theme", next);
    } catch {}
  };
  if (local) $("engine").textContent = "Local engine";
  else $("offline").hidden = false;
  $("comparison-metric").innerHTML = Object.entries(metrics)
    .map(([k, v]) => `<option value="${k}">${v}</option>`)
    .join("");
  const response = await fetch("./samples.json");
  if (!response.ok) throw new Error("The run library could not be loaded.");
  book = await response.json();
  if (book.format !== "fba-studio/1" || !book.runs.length)
    throw new Error("Unexpected run library version.");
  book.runs.forEach((r) => validate(r, book));
  book.published = [];
  try {
    const saved = await fetch("./pairs.json");
    if (!saved.ok) throw new Error("No published pairs");
    const studies = await saved.json();
    book.published = studies.map((s) => checkStudy(s, s.a, s.b));
  } catch {
    notify("Saved studies are unavailable. You can still calculate new pairs in Compare.");
  }
  trials = new StudyPanel($("trials"), book, {
    compute,
    download,
    equal: equalRecord,
    needsPython: () => !local && !readyInBrowser,
    clearNotice: () => {
      $("notice").hidden = true;
    },
    openPair: (a, b) => {
      const left = store(a, false),
        right = store(b, false);
      loadRun(left, right);
      window.scrollTo(0, 0);
      notify("Opened seed " + a.config.seed + " on both sides.");
    },
  });
  loadSaved();
  run = book.runs[0];
  other = partner(run);
  day = run.days.length;
  bind();
  $("load").hidden = true;
  $("app").hidden = false;
  render();
}
start().catch((err) => {
  $("app").hidden = true;
  $("load").hidden = false;
  $("load").textContent =
    "Unable to open Studio. " +
    err.message +
    " Reload this page or run python scripts/studio.py --check from the checkout.";
});
