#!/usr/bin/env python3
"""Build the offline pricing study, documentation, contact page and run snapshots.

The landing page is generated only from the tracked experiment records.
The optional run monitor reads separate API snapshots.
"""

from __future__ import annotations

import argparse
import os
import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

from scripts.studio_model import samples as studio_samples
from tools import build_live_leaderboard as publisher
from tools import portable_studio
from tools.render_study import render
from tools.studio_browser import engine_sources


ROOT_DIR = Path(__file__).parent
DOCS_DIR = ROOT_DIR / "docs"
DOCS_API_DIR = DOCS_DIR / "api"
INDEX_PATH = DOCS_DIR / "index.html"
DOCS_HTML_PATH = DOCS_DIR / "docs" / "index.html"
CONTACT_PATH = DOCS_DIR / "contact.html"

STUDIO_ENGINE = DOCS_DIR / "studio" / "engine.json"
STUDIO_RUNS = DOCS_DIR / "studio" / "samples.json"
DEFAULT_SITE_URL = "https://fbabench.com"


def _get_contact_fallback_email() -> str:
    # Deprecated: we intentionally do not embed real emails in the static site.
    # Keep this for backward compatibility if older content still references it.
    return "contact@fbabench.com"


def _site_url() -> str:
    # Used for canonical URLs and sitemap. Override for staging/dev via env var.
    return os.environ.get("FBA_BENCH_SITE_URL", DEFAULT_SITE_URL).rstrip("/")


def _json_escape(s: str) -> str:
    # Minimal JSON string escape for safe embedding in JSON-LD.
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "")
    )


def _seo_tags(
    *,
    title: str,
    description: str,
    canonical_path: str,
    theme_color: str,
    icon_href: str,
) -> str:
    base = _site_url()
    canonical_url = f"{base}{canonical_path}"
    json_ld = (
        "{"
        '"@context":"https://schema.org",'
        '"@type":"WebSite",'
        f'"name":"{_json_escape("FBA-Bench")}",'
        f'"url":"{_json_escape(base + "/")}"'
        "}"
    )

    # Keep the set small but complete: canonical + OG + Twitter + JSON-LD.
    return f"""
    <meta name="description" content="{description}" />
    <meta name="robots" content="index,follow,max-snippet:-1,max-image-preview:large,max-video-preview:-1" />
    <meta name="theme-color" content="{theme_color}" />
    <link rel="canonical" href="{canonical_url}" />
    <link rel="icon" href="{icon_href}" type="image/svg+xml" />
    <meta property="og:site_name" content="FBA-Bench" />
    <meta property="og:title" content="{title}" />
    <meta property="og:description" content="{description}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{canonical_url}" />
    <meta name="twitter:card" content="summary" />
    <meta name="twitter:title" content="{title}" />
    <meta name="twitter:description" content="{description}" />
    <script type="application/ld+json">{json_ld}</script>""".rstrip()


def write_seo_files() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    base = _site_url()

    robots = f"""User-agent: *
Allow: /

Sitemap: {base}/sitemap.xml
"""
    (DOCS_DIR / "robots.txt").write_text(robots, encoding="utf-8")

    # Include only real HTML entry points.
    url_entries: list[tuple[str, str, str]] = [
        ("/", "monthly", "1.0"),
        ("/studio/", "monthly", "0.9"),
        ("/monitor.html", "weekly", "0.5"),
        ("/docs/", "weekly", "0.6"),
        ("/sim-theater.html", "hourly", "0.5"),
        ("/contact.html", "monthly", "0.3"),
    ]
    if not (DOCS_DIR / "sim-theater.html").exists():
        url_entries = [e for e in url_entries if e[0] != "/sim-theater.html"]

    urls_xml = "\n".join(
        f"""  <url>
    <loc>{base}{path}</loc>
    <changefreq>{freq}</changefreq>
    <priority>{prio}</priority>
  </url>"""
        for path, freq, prio in url_entries
    )
    sitemap = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{urls_xml}
</urlset>
"""
    (DOCS_DIR / "sitemap.xml").write_text(sitemap, encoding="utf-8")


def study_page() -> str:
    return render(
        ROOT_DIR,
        _seo_tags(
            title="FBA-Bench · A pricing experiment in a simulated market",
            description="Replay the same orders under two buyer budget rules and inspect six archived agent records.",
            canonical_path="/",
            theme_color="#f7f8f4",
            icon_href="favicon.svg",
        ),
    )


def write_index_html() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(study_page(), encoding="utf-8", newline="\n")


def _ensure_live_json() -> None:
    """
    The optional run monitor reads docs/api/live.json. It's optional (the page catches 404),
    but keeping a placeholder avoids noisy console errors and keeps docs/_headers meaningful.
    """
    DOCS_API_DIR.mkdir(parents=True, exist_ok=True)
    live_path = DOCS_API_DIR / "live.json"
    if live_path.exists():
        return
    payload = {
        "active": False,
        "status": "idle",
        "completed": 0,
        "total": 0,
        "run_id": None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    live_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def archived_snapshot(mode: str) -> Optional[dict]:
    """Use only tracked public inputs. Local monitor progress belongs to a separate job."""
    root = ROOT_DIR / "public_results" / mode / "openrouter_tier_runs"
    for tier in ("t2", "t1", "t0"):
        path = root / tier / "summary.json"
        if not path.is_file():
            continue
        records = [r for r in publisher.load_records(path) if r.tier.lower() == tier]
        if not records:
            raise ValueError(f"No {tier} records in {path}. Check the selected tier.")
        return publisher.build_leaderboard(
            records,
            tier=tier.upper(),
            active=False,
            run_id=publisher.latest_run(records),
            mode=mode,
        )
    return None


def write_api_snapshots() -> None:
    """Write the default study feed and a separate prompt feed only if data exists."""
    _ensure_live_json()
    agentic = archived_snapshot("agentic")
    prompt = archived_snapshot("prompt")
    default = agentic or prompt
    if default is None:
        raise ValueError(
            "No public records. Restore the public_results snapshots before building."
        )
    publisher.save_snapshot(
        default, DOCS_API_DIR / "leaderboard.json", DOCS_API_DIR / "top10.json"
    )
    if prompt and agentic:
        publisher.save_snapshot(
            prompt,
            DOCS_API_DIR / "leaderboard_prompt.json",
            DOCS_API_DIR / "top10_prompt.json",
        )


def site_matches() -> bool:
    if (
        not portable_studio.matches()
        or not STUDIO_ENGINE.is_file()
        or STUDIO_ENGINE.read_bytes().replace(b"\r\n", b"\n") != engine_sources()
        or not STUDIO_RUNS.is_file()
        or STUDIO_RUNS.read_bytes().replace(b"\r\n", b"\n") != studio_samples()
    ):
        return False
    if (
        not INDEX_PATH.is_file()
        or INDEX_PATH.read_text(encoding="utf-8") != study_page()
    ):
        return False
    snapshot = archived_snapshot("agentic") or archived_snapshot("prompt")
    if not snapshot:
        return False
    try:
        actual = json.loads(
            (DOCS_API_DIR / "leaderboard.json").read_text(encoding="utf-8")
        )
        top = json.loads((DOCS_API_DIR / "top10.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(actual, dict) or not actual.get("generated_at"):
        return False
    snapshot["generated_at"] = actual["generated_at"]
    return snapshot == actual and top == {
        "generated_at": snapshot["generated_at"],
        "rankings": [r for r in snapshot["rankings"] if r.get("rank") is not None][:10],
    }


def write_docs_html() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "docs").mkdir(parents=True, exist_ok=True)

    # Documentation categorization
    sections = [
        {
            "title": "Core",
            "links": [
                {"name": "Overview", "file": "README.md"},
                {"name": "Studio guide", "file": "STARTUP.md"},
                {"name": "Open Studio", "href": "../studio/"},
                {
                    "name": "Development setup",
                    "href": "https://github.com/Bender1011001/FBA-Bench/blob/main/DEV_SETUP.md",
                },
                {"name": "Philosophy", "file": "benchmark_philosophy.md"},
                {"name": "Architecture", "file": "architecture.md"},
            ],
        },
        {
            "title": "Operational",
            "links": [
                {"name": "Simulation Runbook", "file": "RUNBOOK_SIM_BENCHMARK_V1.md"},
                {"name": "Theater Runbook", "file": "RUNBOOK_SIM_THEATER.md"},
                {"name": "Run monitor", "file": "leaderboard_publisher.md"},
            ],
        },
        {
            "title": "Features",
            "links": [
                {"name": "Features Overview", "file": "features_overview.md"},
                {"name": "Codebase Map", "file": "codebase_map.md"},
                {"name": "Agent Runners", "file": "agent_runners.md"},
                {"name": "Simulation Services", "file": "simulation_services.md"},
                {"name": "Services Catalog", "file": "services_catalog.md"},
                {"name": "Market Dynamics", "file": "market_dynamics.md"},
                {"name": "Scenarios System", "file": "scenarios_system.md"},
                {"name": "Benchmarking System", "file": "benchmarking_system.md"},
                {"name": "Metrics Suite", "file": "metrics_suite.md"},
                {"name": "Budget Constraints", "file": "budget_constraints.md"},
                {"name": "Reproducibility", "file": "reproducibility.md"},
                {"name": "Audit & Replay", "file": "audit_and_replay.md"},
                {"name": "Plugin Framework", "file": "plugin_framework.md"},
                {"name": "Red Team Gauntlet", "file": "red_team_gauntlet.md"},
                {"name": "Long-Term Memory & Modes", "file": "cognitive_memory.md"},
                {"name": "Consumer Utility Model", "file": "consumer_utility_model.md"},
                {"name": "Observability Stack", "file": "observability_stack.md"},
                {"name": "Learning Systems", "file": "learning_systems.md"},
                {"name": "Ledger System", "file": "ledger_system.md"},
            ],
        },
        {
            "title": "Business",
            "links": [
                {"name": "Sponsorship", "file": "sponsorship.md"},
                {
                    "name": "Leaderboard Submissions",
                    "file": "leaderboard_submissions.md",
                },
            ],
        },
        {
            "title": "Technical",
            "links": [
                {"name": "API Reference", "file": "API.md"},
                {"name": "API (Routes)", "file": "api/routes_catalog.md"},
                {"name": "API (Extra)", "file": "api/extra_endpoints.md"},
                {"name": "Configuration", "file": "configuration.md"},
                {"name": "Deployment", "file": "deployment.md"},
                {"name": "Observability", "file": "observability.md"},
                {"name": "Testing", "file": "testing.md"},
                {"name": "Performance FAQ", "file": "why_it_takes_hours.md"},
            ],
        },
        {
            "title": "Legal",
            "links": [
                {"name": "Terms of Service", "file": "terms.md"},
                {"name": "Privacy Policy", "file": "privacy.md"},
                {"name": "Legal Disclaimer", "file": "disclaimer.md"},
                {"name": "Contact", "href": "../contact.html"},
            ],
        },
    ]

    sidebar_html = ""

    for sec in sections:
        sidebar_html += f'<div class="doc-nav-group"><div class="doc-nav-title">{sec["title"]}</div><ul class="doc-nav-links">'
        for link in sec["links"]:
            if "href" in link:
                sidebar_html += f'<li><a href="{link["href"]}" class="doc-nav-link">{link["name"]}</a></li>'
            else:
                sidebar_html += f'<li><a href="#{link["file"]}" class="doc-nav-link" data-file="{link["file"]}">{link["name"]}</a></li>'
        sidebar_html += "</ul></div>"

    seo = _seo_tags(
        title="FBA-Bench | Documentation",
        description="Documentation for FBA-Bench: setup, architecture, API reference, deployment, runbooks, and testing.",
        canonical_path="/docs/",
        theme_color="#0a0a0a",
        icon_href="../favicon.svg",
    )

    html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1" />
    <title>FBA-Bench | Documentation</title>
{seo}
    <link rel="stylesheet" href="../style.css" />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet" />
    <!-- Markdown Rendering Dependencies -->
    <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/themes/prism-tomorrow.min.css" />
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/prism.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-python.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-bash.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-json.min.js"></script>
    <style>
      /* Prism theme adjustments for our dark mode */
      pre[class*="language-"] {{ background: #0d0d0d !important; text-shadow: none !important; }}
      code[class*="language-"] {{ text-shadow: none !important; }}
    </style>
  </head>
  <body>
    <div class="bg-grid" aria-hidden="true"></div>

    <header class="wrap header">
      <div class="brand">
        <div class="logo">FBA</div>
        <div class="brand-text">
          <div class="title">FBA-Bench</div>
          <div class="sub">Documentation</div>
        </div>
      </div>
      <div class="right">
        <a href="../index.html" class="chip">Pricing experiment</a>
      </div>
    </header>

    <main class="wrap doc-layout">
      <aside class="doc-sidebar">
        {sidebar_html}
        <footer class="footer" style="padding: 24px 0 0; margin-top: 32px; border-top: 1px solid var(--border);">
          <div class="footer-links" style="flex-direction: column; gap: 8px;">
            <a href="#terms.md">Terms of Service</a>
            <a href="#privacy.md">Privacy Policy</a>
            <a href="#disclaimer.md">Legal Disclaimer</a>
          </div>
          <div style="margin-top: 16px; font-size: 11px;">FBA-Bench &copy; 2026</div>
        </footer>
      </aside>

      <section class="doc-main">
        <h1 style="position: absolute; left: -10000px; top: auto; width: 1px; height: 1px; overflow: hidden;">FBA-Bench Documentation</h1>
        <div id="docContent" class="doc-content">
          <div class="muted">Loading documentation...</div>
        </div>
      </section>
    </main>

    <script>
      const contentDiv = document.getElementById('docContent');
      const navLinks = document.querySelectorAll('.doc-nav-link');

      async function loadDoc(filename) {{
        const source = new URL(filename, 'https://github.com/Bender1011001/FBA-Bench/blob/main/docs/');
        contentDiv.textContent = 'Loading ' + filename + '…';

        // Update active state in sidebar
        navLinks.forEach(link => {{
          if (link.getAttribute('data-file') === filename) {{
            link.classList.add('active');
          }} else {{
            link.classList.remove('active');
          }}
        }});

        try {{
          const res = await fetch('../' + filename, {{ cache: 'no-cache' }});
          if (!res.ok) throw new Error('Failed to load ' + filename);
          const md = await res.text();
          if ((location.hash.slice(1) || 'README.md') !== filename) return;
          if (window.marked) {{
            contentDiv.innerHTML = window.marked.parse(md);
            for (const anchor of contentDiv.querySelectorAll('a[href]')) {{
              const href = anchor.getAttribute('href');
              const linked = [...navLinks].find(a => a.dataset.file === href);
              anchor.href = linked ? linked.href : new URL(href, source).href;
            }}
            if (window.Prism) window.Prism.highlightAllUnder(contentDiv);
          }} else {{
            const fallback = document.createElement('pre');
            fallback.style.whiteSpace = 'pre-wrap';
            fallback.style.overflowWrap = 'anywhere';
            fallback.textContent = md;
            contentDiv.replaceChildren(fallback);
          }}

          // Reset scroll
          window.scrollTo(0, 0);
        }} catch (e) {{
          contentDiv.textContent = 'Unable to load this document. Open the documentation overview from the navigation.';
        }}
      }}

      function handleRoute() {{
        const hash = window.location.hash.substring(1);
        const target = hash || 'README.md';
        if (![...navLinks].some(a => a.dataset.file === target)) {{
          location.replace('#README.md');
          return;
        }}
        loadDoc(target);
      }}

      window.addEventListener('hashchange', handleRoute);
      handleRoute(); // Initial load
    </script>
  </body>
</html>
"""
    DOCS_HTML_PATH.write_text(html, encoding="utf-8")


def write_contact_html() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    seo = _seo_tags(
        title="FBA-Bench | Contact",
        description="Send a message to the FBA-Bench maintainer.",
        canonical_path="/contact.html",
        theme_color="#0a0a0a",
        icon_href="favicon.svg",
    )

    html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1" />
    <title>FBA-Bench | Contact</title>
{seo}
    <link rel="stylesheet" href="style.css" />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet" />
  </head>
  <body>
    <div class="bg-grid" aria-hidden="true"></div>

    <header class="wrap header">
      <div class="brand">
        <div class="logo">FBA</div>
        <div class="brand-text">
          <div class="title">FBA-Bench</div>
          <div class="sub">Contact</div>
        </div>
      </div>
      <div class="right">
        <a href="index.html" class="chip">Pricing experiment</a>
        <a href="docs/" class="chip">Docs</a>
      </div>
    </header>

    <main class="wrap">
      <section class="panel">
        <h1 style="position: absolute; left: -10000px; top: auto; width: 1px; height: 1px; overflow: hidden;">Contact FBA-Bench</h1>
        <div class="panel-h">
          <div class="panel-title">Send a message</div>
          <div class="panel-note">This posts to <span class="mono">/api/v1/contact</span> when the API is available.</div>
        </div>

        <div class="contact-grid">
          <form id="contactForm" class="contact-form" autocomplete="on" novalidate>
            <label class="field">
              <div class="field-k">Your name (optional)</div>
              <input name="name" type="text" maxlength="255" placeholder="Jane Doe" />
            </label>

            <label class="field">
              <div class="field-k">Your email</div>
              <input name="email" type="email" maxlength="255" placeholder="you@example.com" required />
            </label>

            <label class="field">
              <div class="field-k">Subject (optional)</div>
              <input name="subject" type="text" maxlength="255" placeholder="Quick question about FBA-Bench" />
            </label>

            <label class="field">
              <div class="field-k">Message</div>
              <textarea name="message" rows="8" maxlength="10000" placeholder="Write your message..." required></textarea>
            </label>

            <!-- Honeypot: bots will often fill it -->
            <label class="field hp" aria-hidden="true">
              <div class="field-k">Company</div>
              <input name="company" type="text" tabindex="-1" autocomplete="off" />
            </label>

            <div class="actions">
              <button class="btn" type="submit">Send</button>
              <a class="chip" href="https://github.com/Bender1011001/FBA-Bench" target="_blank" rel="noreferrer">github</a>
            </div>

            <div id="contactStatus" class="muted" style="margin-top: 12px;">Ready.</div>
          </form>

          <div class="contact-side">
            <div class="card">
              <div class="card-k">Fallback</div>
              <div class="card-v">If the API is not running (e.g., GitHub Pages), this form cannot deliver. Email: support [at] fbabench [dot] com.</div>
            </div>
            <div class="card">
              <div class="card-k">Privacy</div>
              <div class="card-v">Messages may be stored on the server to help respond.</div>
            </div>
          </div>
        </div>
      </section>
    </main>

    <script>
      const form = document.getElementById("contactForm");
      const statusEl = document.getElementById("contactStatus");

      function setStatus(text, cls) {{
        statusEl.className = cls || "muted";
        statusEl.textContent = text;
      }}

      async function postJson(url, data) {{
        const res = await fetch(url, {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify(data),
        }});
        const contentType = res.headers.get("content-type") || "";
        const body = contentType.includes("application/json") ? await res.json() : await res.text();
        if (!res.ok) {{
          const msg = (body && body.detail) ? body.detail : ("HTTP " + res.status);
          throw new Error(msg);
        }}
        return body;
      }}

      form.addEventListener("submit", async (e) => {{
        e.preventDefault();
        const fd = new FormData(form);
        const payload = {{
          name: (fd.get("name") || "").toString(),
          email: (fd.get("email") || "").toString(),
          subject: (fd.get("subject") || "").toString(),
          message: (fd.get("message") || "").toString(),
          hp: (fd.get("company") || "").toString(),
          source: window.location.pathname,
        }};

        setStatus("Sending...", "muted");
        try {{
          await postJson("/api/v1/contact", payload);
          form.reset();
          setStatus("Sent.", "q-good");
        }} catch (err) {{
          setStatus("Could not send via API (" + err.message + "). Try again later.", "q-warn");
        }}
      }});
    </script>
  </body>
</html>
"""

    CONTACT_PATH.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify the pricing page, Studio engine, replays, offline ZIP and derived JSON without writing files",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print a structured build summary"
    )
    args = parser.parse_args()
    if args.check:
        current = site_matches()
        message = (
            "Study, Studio and snapshots match their inputs"
            if current
            else "Stale study, engine, replays, offline ZIP or derived JSON. Run python generate_github_pages.py"
        )
        print(json.dumps({"ok": current, "message": message}) if args.json else message)
        return 0 if current else 1
    write_seo_files()
    write_api_snapshots()
    STUDIO_RUNS.parent.mkdir(parents=True, exist_ok=True)
    STUDIO_RUNS.write_bytes(studio_samples())
    STUDIO_ENGINE.write_bytes(engine_sources())
    portable_studio.build()
    write_index_html()
    write_docs_html()
    write_contact_html()
    print(
        json.dumps({"ok": True, "site": "docs/"})
        if args.json
        else "Site built in docs/"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
