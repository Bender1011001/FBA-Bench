// Exercise the worker lifecycle without downloading a Python runtime.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { comparison } from "../../docs/studio/views.js";
import { runInBrowser } from "../../docs/studio/web-sim.js";

const samples = JSON.parse(readFileSync(new URL("../../docs/studio/samples.json", import.meta.url)));
const reference = samples.runs[0];
const config = { ...reference.config, adjustment: 5 };

test("the comparison shows only the settings that changed", () => {
  const [a, b] = samples.runs;
  const html = comparison(a, b, 30);
  assert.match(html, /<dt>Pricing<\/dt>/);
  assert.doesNotMatch(html, /<dt>Scenario<\/dt>/);
  assert.doesNotMatch(html, /<dt>Opening cash<\/dt>/);
  assert.match(html, /Adaptive/);
  assert.match(html, /List price/);
});

test("worker startup, cancellation, retries and reuse keep results isolated", async (t) => {
  const original = globalThis.Worker;
  const threads = [];
  globalThis.Worker = class {
    constructor(url, options) {
      assert.equal(options.type, "module");
      assert.ok(url.pathname.endsWith("/engine.js"));
      threads.push(this);
    }
    postMessage(request) {
      this.request = request;
    }
    terminate() {
      this.stopped = true;
    }
  };
  t.after(() => {
    if (original === undefined) delete globalThis.Worker;
    else globalThis.Worker = original;
  });
  const notes = [];
  const start = (c) => runInBrowser(config, reference, c.signal, (note) => notes.push(note));
  const first = new AbortController();
  const pending = start(first);
  const cancelled = threads[0];
  assert.deepEqual(cancelled.request.config, config);
  assert.ok(!("days" in cancelled.request.reference));
  const late = cancelled.onmessage;
  assert.throws(() => start(first), /current run/);
  first.abort();
  await assert.rejects(pending, { name: "AbortError" });
  assert.ok(cancelled.stopped);
  await assert.rejects(start(first), { name: "AbortError" });
  assert.equal(threads.length, 1);

  const next = new AbortController();
  const failed = start(next);
  late({ data: { result: "discarded" } });
  threads[1].onerror(new Event("error"));
  await assert.rejects(failed, /jsDelivr/);
  assert.ok(threads[1].stopped);

  const retry = start(next);
  threads[2].onmessage({ data: { progress: "Checking reference" } });
  assert.equal(notes.at(-1), "Checking reference");
  threads[2].onmessage({ data: { result: "complete" } });
  assert.equal(await retry, "complete");
  const again = start(next);
  assert.equal(threads.length, 3);
  threads[2].onmessage({ data: { error: "Reference mismatch" } });
  await assert.rejects(again, /Reference mismatch/);
  assert.ok(threads[2].stopped);
});
