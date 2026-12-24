// Loaded on demand. A cancelled or failed worker must never populate a later request.
let worker;
let busy = false;

export function runInBrowser(config, reference, signal, report) {
  if (busy) throw new Error("Wait for the current run or cancel it.");
  return new Promise((resolve, reject) => {
    const closed = new DOMException("Cancelled", "AbortError");
    if (signal.aborted) return reject(closed);
    const fresh = !worker;
    worker ??= new Worker(new URL("./engine.js", import.meta.url), {
      type: "module",
      name: "T2 market",
    });
    busy = true;
    const active = worker;
    const timeout = setTimeout(
      () =>
        finish(
          new Error("Python took too long to load. Check your connection or use a published example.")
        ),
      60000
    );
    const stop = () => finish(closed);
    function finish(error, value) {
      if (!busy || worker !== active) return;
      busy = false;
      clearTimeout(timeout);
      signal.removeEventListener("abort", stop);
      active.onmessage = active.onerror = active.onmessageerror = null;
      if (error) {
        active.terminate();
        worker = undefined;
        reject(error);
      } else resolve(value);
    }
    signal.addEventListener("abort", stop, { once: true });
    active.onerror = active.onmessageerror = (event) => {
      event.preventDefault();
      finish(
        new Error(
          "Browser Python is unavailable. Check your connection to jsDelivr, use the example settings or launch Studio locally."
        )
      );
    };
    active.onmessage = ({ data }) => {
      if (data.progress) return report(data.progress);
      if (data.error || !data.result)
        return finish(new Error(data.error || "No run returned. Try again."));
      finish(null, data.result);
    };
    report(fresh ? "Loading Python in this tab…" : "Running the market…");
    const { config: defaults, id, offers_id } = reference;
    try {
      active.postMessage({ config, reference: { config: defaults, id, offers_id } });
    } catch (error) {
      finish(error);
    }
  });
}
