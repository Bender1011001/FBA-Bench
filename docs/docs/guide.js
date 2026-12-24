// The fragment selects a bundled guide. The optional part after a second # selects a heading.
(() => {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const article = $("#docContent");
  const guides = $("#guides");
  const drawer = $("#drawer");
  const search = $("#filter");
  const narrow = matchMedia("(max-width: 860px)");
  const links = [...guides.querySelectorAll(".doc-nav-link")];
  const routes = new Map(links.filter((a) => a.dataset.file).map((a) => [a.dataset.file, a]));
  const sourceBase = "https://github.com/Bender1011001/FBA-Bench/blob/main/docs/";
  const outline = $("#outline");
  const toc = outline.querySelector("ol");
  const scroller = guides.querySelector(".scroll");
  const currentName = () => location.hash.slice(1).split("#")[0] || "README.md";

  // Rendering is optional. A blocked CDN must leave the articles and source links readable.
  const parser = new Promise((resolve) => {
    const script = document.createElement("script");
    const timeout = setTimeout(() => resolve(null), 5500);
    script.src = "https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js";
    script.crossOrigin = "anonymous";
    script.integrity = "sha384-948ahk4ZmxYVYOc+rxN1H2gM1EJ2Duhp7uHtZ4WSLkV4Vtx5MUqnV+l7u9B+jFv+";
    script.onload = script.onerror = () => {
      clearTimeout(timeout);
      resolve(window.marked || null);
    };
    document.head.append(script);
  });

  function filterGuides() {
    const terms = search.value.trim().toLowerCase().split(/\s+/);
    let count = 0;
    for (const a of links) {
      const text = [
        a.textContent,
        a.dataset.file || "",
        a.closest(".doc-nav-group").querySelector("h2").textContent,
      ]
        .join(" ")
        .toLowerCase()
        .replace(/[_-]/g, " ");
      a.parentElement.hidden = !terms.every((word) => text.includes(word.replace(/[_-]/g, " ")));
      if (!a.parentElement.hidden) count++;
    }
    for (const group of guides.querySelectorAll(".doc-nav-group")) {
      group.hidden = !group.querySelector("li:not([hidden])");
    }
    $("#match").textContent = !terms[0]
      ? ""
      : count
        ? `${count} result${count === 1 ? "" : "s"}`
        : "No matches. Try a shorter title.";
    scroller.scrollTop = 0;
  }

  function revealSelection() {
    const active = routes.get(currentName());
    if (!active || !scroller.clientHeight) return;
    const box = scroller.getBoundingClientRect();
    const item = active.getBoundingClientRect();
    if (item.top < box.top || item.bottom > box.bottom) {
      scroller.scrollTop += item.top - box.top - box.height / 3;
    }
  }

  function openGuides() {
    if (narrow.matches && !drawer.open) {
      drawer.append(guides);
      drawer.showModal();
      revealSelection();
    }
    search.focus();
    search.select();
  }

  $("#browse").addEventListener("click", openGuides);
  drawer.addEventListener("close", () => {
    $("#sidebar").append(guides);
    search.value = "";
    filterGuides();
    revealSelection();
  });
  narrow.addEventListener("change", () => {
    if (drawer.open) drawer.close();
    revealSelection();
  });
  $(".skip").addEventListener("click", (event) => {
    event.preventDefault();
    article.focus();
  });
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "/" &&
      event.target !== search &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey
    ) {
      event.preventDefault();
      openGuides();
    }
  });
  search.addEventListener("input", filterGuides);
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      guides.querySelector("li:not([hidden]) a")?.click();
    }
    if (event.key === "Escape" && search.value) {
      event.preventDefault();
      search.value = "";
      filterGuides();
      revealSelection();
    }
  });

  guides.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-file]");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (drawer.open) drawer.close();
    if (search.value) {
      search.value = "";
      filterGuides();
    }
    if (location.hash === link.hash) {
      event.preventDefault();
      revealSelection();
      scrollTo(0, 0);
      article.focus({ preventScroll: true });
    }
  });

  function decorateCode(pre) {
    const code = pre.querySelector("code");
    if (!code) return;
    const bar = document.createElement("div");
    bar.className = "code-head";
    const label = code.className.replace(/^language-/, "");
    bar.textContent = /^(?:sh|shell|bash|console)$/.test(label) ? "Terminal" : label || "Example";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Copy";
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(code.textContent.replace(/\n$/, ""));
        button.textContent = "Copied";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        button.textContent = "Selected";
      }
      setTimeout(() => {
        button.textContent = "Copy";
      }, 1650);
    });
    bar.append(button);
    pre.before(bar);
  }

  function decorateTable(table) {
    const region = document.createElement("div");
    region.className = "table";
    region.setAttribute("role", "region");
    region.setAttribute("aria-label", table.querySelector("caption")?.textContent || "Data table");
    region.tabIndex = 0;
    table.before(region);
    region.append(table);
  }

  function connectLinks(name, source) {
    for (const a of article.querySelectorAll("a[href]")) {
      const href = a.getAttribute("href");
      let target;
      try {
        target = new URL(href, source);
      } catch {
        continue;
      }
      const filePath = target.origin + target.pathname;
      const route = filePath.startsWith(sourceBase) && filePath.slice(sourceBase.length);
      if (routes.has(route) && !target.search) {
        a.href = "#" + route + target.hash;
      } else if (href.startsWith("#")) {
        a.href = "#" + name + href;
      } else {
        a.href = target.href;
      }
    }
    for (const image of article.querySelectorAll("img[src]")) {
      const href = image.getAttribute("src");
      image.src = new URL(href, new URL("../" + name, location.href)).href;
    }
  }

  let sections = [];
  function markSection() {
    if (!sections.length || outline.hidden) return;
    const active = sections.filter(([h]) => h.getBoundingClientRect().top <= 128).pop();
    for (const pair of sections) {
      if (pair === active) pair[1].setAttribute("aria-current", "location");
      else pair[1].removeAttribute("aria-current");
    }
  }
  window.addEventListener("scroll", markSection, { passive: true });

  function headlines(name) {
    const used = new Set();
    sections = [];
    toc.replaceChildren();
    for (const heading of article.querySelectorAll("h2,h3,h4")) {
      const slug =
        heading.textContent
          .trim()
          .toLowerCase()
          .replace(/[^\p{L}\p{N}\s_-]/gu, "")
          .replace(/\s/g, "-") || "section";
      let id = slug;
      for (let i = 1; used.has(id); i++) id = slug + "-" + i;
      used.add(id);
      heading.id = "guide-" + id;
      if (heading.tagName !== "H2") continue;
      const link = document.createElement("a");
      link.textContent = heading.textContent;
      link.href = "#" + name + "#" + id;
      const item = document.createElement("li");
      item.append(link);
      toc.append(item);
      sections.push([heading, link]);
    }
    outline.hidden = !sections.length;
  }

  function position() {
    const fragment = location.hash.split("#")[2];
    let target;
    if (fragment) {
      try {
        target = document.getElementById("guide-" + decodeURIComponent(fragment));
      } catch {
        /* An invalid fragment falls back to the article heading. */
      }
    }
    if (target) target.scrollIntoView();
    else scrollTo(0, 0);
    markSection();
  }

  let rendered, pending;
  async function loadGuide() {
    const name = currentName();
    const link = routes.get(name);
    if (!link) {
      location.replace("#README.md");
      return;
    }
    if (pending) pending.abort();
    if (name === rendered) {
      position();
      return;
    }
    pending = new AbortController();
    const { signal } = pending;
    rendered = null;
    for (const a of routes.values()) a.removeAttribute("aria-current");
    link.setAttribute("aria-current", "page");
    $("#category").textContent = link.closest(".doc-nav-group").querySelector("h2").textContent;
    const source = new URL(name, sourceBase);
    $("#source").href = source.href;
    document.title = link.textContent + " · FBA-Bench Docs";
    revealSelection();
    outline.hidden = true;
    article.setAttribute("aria-busy", "true");
    article.textContent = "Loading guide…";
    try {
      const response = await fetch("../" + name, { cache: "no-cache", signal });
      if (!response.ok) throw new Error("Guide unavailable");
      const [md, renderer] = await Promise.all([response.text(), parser]);
      if (signal.aborted) return;
      if (renderer) {
        article.innerHTML = renderer.parse(md);
        connectLinks(name, source);
        for (const pre of article.querySelectorAll("pre")) decorateCode(pre);
        for (const table of article.querySelectorAll("table")) decorateTable(table);
      } else {
        const heading = document.createElement("h1");
        const fallback = document.createElement("pre");
        heading.textContent = link.textContent;
        fallback.textContent = md.replace(/^# [^\n]+\n+/, "");
        article.replaceChildren(heading, fallback);
      }
      headlines(name);
      rendered = name;
    } catch {
      if (signal.aborted) return;
      const retry = document.createElement("button");
      retry.textContent = "Try again";
      retry.addEventListener("click", loadGuide);
      const note = document.createElement("p");
      note.className = "error";
      note.textContent = "This guide could not be loaded. Try again or open the source on GitHub.";
      article.replaceChildren(note, retry);
    }
    article.removeAttribute("aria-busy");
    if (document.activeElement !== search) article.focus({ preventScroll: true });
    position();
  }
  window.addEventListener("hashchange", loadGuide);
  loadGuide();
})();
