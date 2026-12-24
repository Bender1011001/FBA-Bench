#!/usr/bin/env python3
"""Build the offline pricing study, documentation, contact page and run snapshots.

The landing page is generated only from the tracked experiment records.
The optional run monitor reads separate API snapshots.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Optional, TypedDict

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
        or not CONTACT_PATH.is_file()
        or CONTACT_PATH.read_text(encoding="utf-8") != contact_page()
        or not all(
            (DOCS_DIR / name).is_file() for name in ("contact.js", "contact.css")
        )
        or not DOCS_HTML_PATH.is_file()
        or DOCS_HTML_PATH.read_text(encoding="utf-8") != documentation_page()
        or not all(
            (DOCS_HTML_PATH.parent / name).is_file()
            for name in ("guide.js", "guide.css")
        )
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


class GuideSection(TypedDict):
    title: str
    links: list[dict[str, str]]


def documentation_page() -> str:
    """Keep routes, source paths and the rendered navigation in sync."""
    sections: list[GuideSection] = [
        {
            "title": "Get started",
            "links": [
                {"name": "Overview", "file": "README.md"},
                {"name": "Studio guide", "file": "STARTUP.md"},
                {
                    "name": "Development setup",
                    "href": "https://github.com/Bender1011001/FBA-Bench/blob/main/DEV_SETUP.md",
                },
                {"name": "Philosophy", "file": "benchmark_philosophy.md"},
                {"name": "Architecture", "file": "architecture.md"},
            ],
        },
        {
            "title": "Run and monitor",
            "links": [
                {"name": "Simulation Runbook", "file": "RUNBOOK_SIM_BENCHMARK_V1.md"},
                {"name": "Theater Runbook", "file": "RUNBOOK_SIM_THEATER.md"},
                {"name": "Run monitor", "file": "leaderboard_publisher.md"},
            ],
        },
        {
            "title": "Simulator",
            "links": [
                {"name": "Features Overview", "file": "features_overview.md"},
                {"name": "Codebase Map", "file": "codebase_map.md"},
                {"name": "Agent Runners", "file": "agent_runners.md"},
                {"name": "Simulation Services", "file": "simulation_services.md"},
                {"name": "Services Catalog", "file": "services_catalog.md"},
                {"name": "Market Dynamics", "file": "market_dynamics.md"},
                {"name": "Scenario replay and scoring", "file": "scenarios_system.md"},
                {"name": "Checking a benchmark result", "file": "benchmarking_system.md"},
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
            "title": "Project",
            "links": [
                {"name": "Sponsorship", "file": "sponsorship.md"},
                {
                    "name": "Leaderboard Submissions",
                    "file": "leaderboard_submissions.md",
                },
            ],
        },
        {
            "title": "Reference",
            "links": [
                {"name": "API Reference", "file": "API.md"},
                {"name": "API guide", "file": "api/README.md"},
                {"name": "Route catalog", "file": "api/routes_catalog.md"},
                {"name": "Additional endpoints", "file": "api/extra_endpoints.md"},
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

    parts = []
    routes: set[str] = set()
    for sec in sections:
        title = escape(sec["title"])
        parts.append(f'<div class="doc-nav-group"><h2>{title}</h2><ul>')
        for link in sec["links"]:
            name = escape(link["name"])
            filename = link.get("file")
            if filename:
                if filename in routes or not (DOCS_DIR / filename).is_file():
                    raise ValueError(
                        f"Duplicate or missing guide {filename}. Check the documentation navigation."
                    )
                routes.add(filename)
                key = escape(filename)
                attrs = f'href="#{key}" data-file="{key}"'
            else:
                attrs = f'href="{escape(link["href"])}"'
                if link["href"].startswith("https://"):
                    name += ' <span aria-hidden="true">↗</span>'
            parts.append(f'<li><a class="doc-nav-link" {attrs}>{name}</a></li>')
        parts.append("</ul></div>")
    seo = _seo_tags(
        title="Documentation · FBA-Bench",
        description="Replay a market, score observed outcomes and verify simulator results with the FBA-Bench guides.",
        canonical_path="/docs/",
        theme_color="#f7f8f4",
        icon_href="../studio/mark.svg",
    )
    template = (ROOT_DIR / "site/guides.html.in").read_text(encoding="utf-8")
    return template.replace("{{SEO}}", seo.strip()).replace(
        "{{NAVIGATION}}", "\n          ".join(parts)
    )


def write_docs_html() -> None:
    DOCS_HTML_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOCS_HTML_PATH.write_text(documentation_page(), encoding="utf-8", newline="\n")


def contact_page() -> str:
    seo = _seo_tags(
        title="Contact · FBA-Bench",
        description="Ask about FBA-Bench or report a reproducible simulation issue.",
        canonical_path="/contact.html",
        theme_color="#f7f8f4",
        icon_href="studio/mark.svg",
    )
    template = (ROOT_DIR / "site/contact.html.in").read_text(encoding="utf-8")
    return template.replace("{{SEO}}", seo.strip())


def write_contact_html() -> None:
    CONTACT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTACT_PATH.write_text(contact_page(), encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify the pricing page, documentation, contact page, Studio engine, replays, offline ZIP and derived JSON without writing files",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print a structured build summary"
    )
    args = parser.parse_args()
    if args.check:
        current = site_matches()
        message = (
            "Study, guides, contact page, Studio and snapshots match their inputs"
            if current
            else "Stale study, guide, contact page, engine, replays, offline ZIP or derived JSON. Run python generate_github_pages.py"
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
