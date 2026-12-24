// Only a receipt from the contact API confirms that it stored a message.
(() => {
  "use strict";
  const form = document.getElementById("contactForm");
  const button = form.querySelector('button[type="submit"]');
  const note = document.getElementById("contactStatus");
  const message = form.elements.namedItem("message");
  const fields = [...form.querySelectorAll("input,textarea")];
  function status(state, text) {
    note.dataset.state = state;
    note.textContent = text;
  }
  form.addEventListener("input", () => {
    message.setCustomValidity("");
    status("", "");
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    const draft = new FormData(form);
    if (draft.get("message").trim().length < 5) {
      message.setCustomValidity("Please enter at least five characters after trimming spaces.");
      message.reportValidity();
      return;
    }
    const payload = {
      name: draft.get("name"),
      email: draft.get("email"),
      subject: draft.get("subject"),
      message: draft.get("message"),
      hp: draft.get("company"),
      source: location.pathname,
    };
    for (const field of fields) field.readOnly = true;
    button.disabled = true;
    status("pending", "Sending…");
    const request = new AbortController();
    const timer = setTimeout(() => request.abort(), 15000);
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: request.signal,
        redirect: "error",
      });
      if (
        response.status !== 202 ||
        !response.headers.get("content-type")?.includes("application/json")
      ) {
        throw new Error("No API receipt");
      }
      const receipt = await response.json();
      if (receipt?.status !== "received" || typeof receipt.id !== "string" || !receipt.id.trim()) {
        throw new Error("Missing message ID");
      }
      form.reset();
      status("received", "Message received. Thank you.");
    } catch {
      status(
        "error",
        "Could not confirm delivery. Your draft is still here. Copy it before leaving or use the email address on this page.",
      );
    } finally {
      clearTimeout(timer);
      for (const field of fields) field.readOnly = false;
      button.disabled = false;
    }
  });
  button.disabled = false;
})();
