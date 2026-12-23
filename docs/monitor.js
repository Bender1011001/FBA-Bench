(() => {
  "use strict";
  const mode = new URLSearchParams(location.search).get("mode");
  const requested = ["agentic", "prompt"].includes(mode) ? mode : "";
  const money = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
  const integer = new Intl.NumberFormat("en-US");
  const snapshot = document.getElementById("snapshot");
  const table = document.querySelector(".run-table");
  const raw = document.getElementById("raw");
  const progress = document.getElementById("progress");
  const feed = document.getElementById("feed");

  async function getJSON(url) {
    try {
      const response = await fetch(url, {cache: "no-store"});
      if (!response.ok) return null;
      const record = await response.json();
      return record && typeof record === "object" && !Array.isArray(record) ? record : null;
    } catch {
      // Some static hosts return the landing page for an absent optional feed.
      return null;
    }
  }

  async function readSnapshot() {
    const primary = "api/leaderboard.json";
    const data = await getJSON(primary);
    if (!requested || data?.metric_mode === requested) return {url: primary, data};
    const url = `api/leaderboard_${requested}.json`;
    const other = await getJSON(url);
    return {url, data: other?.metric_mode === requested ? other : null};
  }

  function render({url, data}) {
    raw.hidden = true;
    table.hidden = true;
    const tbody = table.querySelector("tbody");
    tbody.replaceChildren();
    if (!Array.isArray(data?.rankings) || !["prompt", "agentic"].includes(data.metric_mode)) {
      snapshot.textContent = requested ? `No ${requested} snapshot is published.` : "No run snapshot is available.";
      return;
    }
    const prompt = data.metric_mode === "prompt";
    raw.href = url;
    raw.hidden = false;
    const rows = data.rankings.filter(r => r && typeof r === "object");
    rows.sort((a, b) => String(a.model_name).localeCompare(String(b.model_name)));
    snapshot.textContent = `${prompt ? "Prompt" : "Agent"} snapshot · ${rows.length} records · Built ${data.generated_at || "at an unknown time"}`;
    document.getElementById("metric").textContent = prompt ? "Quality" : "Profit";
    const headings = Array.from(table.querySelectorAll("thead th"), th => th.textContent);
    for (const row of rows) {
      const tr = document.createElement("tr");
      const value = prompt ? row.quality_score : row.total_profit;
      const complete = row.success === true && Number.isFinite(value);
      const provisional = row.record_status === "in_progress";
      const status = provisional ? "In progress" : !complete ? "Incomplete" : row.error_count > 0 ? "Reported errors" : "Completed";
      const score = provisional && Number.isFinite(row.profit_so_far)
        ? money.format(row.profit_so_far) + " so far"
        : complete ? (prompt ? value.toFixed(2) : money.format(value)) : "—";
      const date = typeof row.timestamp === "string" ? row.timestamp.slice(0,10) : "—";
      const cells = [
        row.model_name || row.model_slug || "Unknown", date, status, score,
        Number.isFinite(row.error_count) ? integer.format(row.error_count) : "—",
        Number.isFinite(row.total_tokens) ? integer.format(row.total_tokens) : "—"
      ];
      cells.forEach((value, i) => {
        const cell = document.createElement(i === 0 ? "th" : "td");
        if (i === 0) cell.scope = "row";
        cell.dataset.label = headings[i];
        cell.textContent = value;
        tr.append(cell);
      });
      tbody.append(tr);
    }
    table.hidden = rows.length === 0;
  }

  async function update() {
    const [current, live] = await Promise.all([readSnapshot(), getJSON("api/live.json")]);
    render(current);
    const active = live?.active === true;
    feed.hidden = typeof live?.active !== "boolean";
    if (!feed.hidden) feed.href = "api/live.json";
    const amount = Number.isInteger(live?.completed) && Number.isInteger(live?.total)
      ? ` · ${live.completed} of ${live.total}` : "";
    progress.textContent = active ? `Publisher reports an active run${amount}` : "No active run reported.";
    window.setTimeout(update, active ? 10000 : 60000);
  }

  for (const link of document.querySelectorAll(".mode-select a")) {
    if ((new URL(link.href).searchParams.get("mode") || "") === requested) {
      link.setAttribute("aria-current", "page");
    }
  }
  update();
})();
