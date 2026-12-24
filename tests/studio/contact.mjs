// Run the actual form script with a local substitute for the browser and contact service.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../../docs/contact.js", import.meta.url), "utf8");

function load(fetch) {
  const button = { disabled: true };
  const status = { dataset: {} };
  const fields = [{ readOnly: false }];
  const listeners = {};
  const draft = {
    name: "Fixture",
    email: "test@example.com",
    subject: "",
    message: "Local simulation.",
    company: "",
  };
  const form = {
    action: "/api/v1/contact",
    elements: {
      namedItem() {
        return fields[0];
      },
    },
    querySelector: () => button,
    querySelectorAll: () => fields,
    addEventListener(name, handler) {
      listeners[name] = handler;
    },
    reset() {
      draft.message = "";
    },
  };
  runInNewContext(source, {
    document: { getElementById: (id) => ({ contactForm: form, contactStatus: status })[id] },
    FormData: class {
      get(name) {
        return draft[name];
      }
    },
    location: { pathname: "/contact.html" },
    AbortController,
    clearTimeout,
    setTimeout,
    fetch,
  });
  assert.equal(button.disabled, false);
  return { button, fields, draft, status, send: () => listeners.submit({ preventDefault() {} }) };
}

for (const [label, response] of [
  ["HTML from a static host", new Response("<html>Home</html>")],
  ["rejection", Response.json({ detail: "invalid" }, { status: 400 })],
  ["no message ID", Response.json({ status: "received" }, { status: 202 })],
  ["unconfirmed receipt", Response.json({ id: "unused", status: "unknown" }, { status: 202 })],
  ["unavailable service", null],
]) {
  test(`Preserve the contact draft on ${label}`, async () => {
    const { send, button, status, draft, fields } = load(async () => {
      if (!response) throw new Error("no connection");
      return response;
    });
    await send();
    assert.equal(draft.message, "Local simulation.");
    assert.equal(status.dataset.state, "error");
    assert.equal(button.disabled, false);
    assert.equal(fields[0].readOnly, false);
  });
}

test("Only one request at a time and only a stored message clears the form", async () => {
  let finish;
  const response = new Promise((resolve) => {
    finish = resolve;
  });
  const calls = [];
  const { send, button, status, draft, fields } = load((url, options) => {
    calls.push({ url, options });
    return response;
  });
  const first = send();
  assert.equal(button.disabled, true);
  assert.equal(fields[0].readOnly, true);
  await send();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/v1/contact");
  assert.equal(calls[0].options.method, "POST");
  assert.equal(JSON.parse(calls[0].options.body).message, draft.message);
  finish(Response.json({ status: "received", id: "example-receipt", emailed: false }, { status: 202 }));
  await first;
  assert.equal(status.dataset.state, "received");
  assert.equal(draft.message, "");
  assert.equal(button.disabled, false);
  assert.equal(fields[0].readOnly, false);
});
