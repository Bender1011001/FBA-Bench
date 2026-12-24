"""Start FBA-Bench Studio on this computer, or produce a T2 replay without a browser."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .studio_model import SITE, samples, simulate
else:
    from studio_model import SITE, samples, simulate

ASSETS = {
    "index.html": "text/html;charset=utf-8",
    "studio.css": "text/css;charset=utf-8",
    "studio.js": "text/javascript;charset=utf-8",
    "ui.js": "text/javascript;charset=utf-8",
    "views.js": "text/javascript;charset=utf-8",
    "chart.js": "text/javascript;charset=utf-8",
    "data.js": "text/javascript;charset=utf-8",
    "samples.json": "application/json",
    "trials.css": "text/css;charset=utf-8",
    "trials.js": "text/javascript;charset=utf-8",
    "pairs.json": "application/json",
    "mark.svg": "image/svg+xml",
}
STATIC = b'name="studio" content="replay"'
LOCAL = b'name="studio" content="local"'


class Handler(BaseHTTPRequestHandler):
    """Expose only the Studio assets and the in-memory T2 runner."""

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, code: int, body: bytes, mime: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, code: int, message: str) -> None:
        self._send(code, json.dumps({"error": message}).encode())

    def _allowed(self) -> bool:
        port = self.server.server_port
        host = self.headers.get("Host")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin == f"http://{host}"

    def do_GET(self) -> None:
        if not self._allowed():
            return self._error(
                403, "Open Studio at the local address printed at startup."
            )
        name = urlsplit(self.path).path.removeprefix("/") or "index.html"
        if name not in ASSETS:
            return self._error(404, "Open the Studio home page at /.")
        try:
            body = (SITE / name).read_bytes()
        except OSError:
            return self._error(
                500, f"Missing docs/studio/{name}. Restore the checkout."
            )
        if name == "index.html":
            body = body.replace(STATIC, LOCAL)
        self._send(HTTPStatus.OK, body, ASSETS[name])

    do_HEAD = do_GET

    def do_POST(self) -> None:
        if not self._allowed():
            return self._error(403, "Use the local Studio origin.")
        if self.path != "/api/run":
            return self._error(404, "Submit run settings to /api/run.")
        if self.headers.get_content_type() != "application/json":
            return self._error(415, "Set Content-Type to application/json.")
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 < length <= 4096:
                return self._error(
                    413, "Submit a JSON settings object of at most 4096 bytes."
                )
            payload = json.loads(self.rfile.read(length))
            run = simulate(payload)
        except (ValueError, RecursionError) as exc:
            return self._error(400, str(exc))
        except RuntimeError as exc:
            return self._error(500, str(exc))
        self._send(
            200, json.dumps(run, separators=(",", ":"), allow_nan=False).encode()
        )


def server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=8765, help="Local port, or 0 for an available port"
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--check",
        action="store_true",
        help="Recompute the nine published runs and check the Studio files",
    )
    action.add_argument(
        "--open",
        action="store_true",
        help="Open the browser when the local server starts",
    )
    action.add_argument(
        "--run",
        metavar="JSON",
        type=Path,
        help="Run a JSON settings file once without a server",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the complete replay from --run to a new JSON file",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable output or the full replay",
    )
    args = parser.parse_args()
    if args.output and not args.run:
        parser.error("Supply a settings file with --run to use --output.")

    def emit(data: dict, text: str) -> None:
        print(
            json.dumps(data, separators=(",", ":")) if args.json else text, flush=True
        )

    try:
        if args.run:
            result = simulate(json.loads(args.run.read_text(encoding="utf-8-sig")))
            if args.output:
                with args.output.open("x", encoding="utf-8", newline="\n") as stream:
                    json.dump(result, stream, separators=(",", ":"))
                    stream.write("\n")
            last = result["days"][-1]
            summary = {
                "id": result["id"],
                "day": last["day"],
                "cash": last["cash"],
                "output": str(args.output or ""),
            }
            emit(
                summary if args.output else result,
                (
                    f"Run {result['id']} · day {last['day']} · closing cash ${last['cash']/100:,.2f} · "
                    f"{last['filled']}/{last['offers']} orders filled\n"
                    + (
                        f"Replay saved to {args.output}"
                        if args.output
                        else "Use --json for daily records or --output FILE to save a replay."
                    )
                ),
            )
            return 0

        for name in ASSETS:
            if not (SITE / name).is_file():
                raise ValueError(f"Missing docs/studio/{name}. Restore the checkout.")
        if (SITE / "index.html").read_bytes().count(STATIC) != 1:
            raise ValueError(
                "Restore the Studio mode marker in docs/studio/index.html."
            )
        if args.check:
            expected = samples()
            if (SITE / "samples.json").read_bytes().replace(b"\r\n", b"\n") != expected:
                raise ValueError(
                    "Replays differ. Run python generate_github_pages.py and review the change."
                )
            count = len(json.loads(expected)["runs"])
            emit(
                {"ok": True, "runs": count},
                f"Reproduced {count} T2 runs. Studio files present.",
            )
            return 0
        if not 0 <= args.port <= 65535:
            raise ValueError("Use a port between 0 and 65535.")
        with server(args.port) as httpd:
            url = f"http://127.0.0.1:{httpd.server_port}/"
            emit(
                {"url": url, "engine": "T2"},
                f"FBA-Bench Studio · {url}\nPress Ctrl+C to stop.",
            )
            if args.open:
                webbrowser.open(url)
            httpd.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, RecursionError) as exc:
        message = str(exc)
        if not args.run and isinstance(exc, OSError):
            message += " Try --port 0 if the port is in use."
        elif isinstance(exc, FileExistsError):
            message += " Choose a new --output name."
        print(json.dumps({"error": message}) if args.json else message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
