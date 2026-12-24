// This worker loads only for custom runs on the published site.
// No settings or replay files are sent to the Python distributor.
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

async function prepare(reference) {
  const [python, response] = await Promise.all([loadPyodide(), fetch("./engine.json")]);
  if (!response.ok) throw new Error("Missing engine sources");
  const source = await response.json();
  self.postMessage({ progress: "Checking the market against a published run…" });
  for (const name of ["run_t2_agentic_sim.py", "studio_model.py"]) {
    if (typeof source[name] !== "string") throw new Error("Missing module");
    python.FS.writeFile(name, source[name], { encoding: "utf8" });
  }
  python.runPython("import json\nfrom studio_model import simulate");
  const run = (config) => {
    python.globals.set("settings_json", JSON.stringify(config));
    return JSON.parse(python.runPython("json.dumps(simulate(json.loads(settings_json)))"));
  };
  const check = run(reference.config);
  if (check.id !== reference.id || check.offers_id !== reference.offers_id)
    throw new Error("Reference mismatch");
  return run;
}

let engine;
self.onmessage = async ({ data }) => {
  try {
    if (!engine) engine = await prepare(data.reference);
    self.postMessage({ progress: "Simulating " + data.config.days + " days…" });
    const result = engine(data.config);
    self.postMessage({ result });
  } catch {
    self.postMessage({
      error: engine
        ? "The market could not finish this run. Check the settings or try the local app."
        : "The browser engine could not start or verify its example. Reload, use a published example or run Studio locally.",
    });
  }
};
