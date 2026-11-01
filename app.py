"""A small local web page for the tool: paste feedback, review every edit, switch edits off.

    python app.py            # then open http://localhost:8765

Runs fully on this Mac (bound to 127.0.0.1); text goes to the local model only.

Endpoints:
    POST /redact {text}                 -> the full report: chunks, edits, entities, validation
    POST /apply  {doc_id, enabled: [..]} -> text with only the kept edits, re-validated

Python applies every edit (redact.core.apply_at); the page only displays results.
"""

import argparse
import json
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from redact.pipeline import Config, apply_selection, clean
from redact.policy import PRESETS

ROOT = Path(__file__).resolve().parent
PAGE = (ROOT / "app.html").read_bytes()
MAX_CHARS = 100_000          # about 15,000 words; above this the request is refused, never cut
KEEP_DOCS = 32               # reports kept in memory for /apply; nothing is written to disk
model, lock, config = None, Lock(), Config()
docs = OrderedDict()


def handle_redact(body):
    text = str(body.get("text", ""))
    if len(text) > MAX_CHARS:
        return 413, {"error": f"This text is {len(text):,} characters; the limit is {MAX_CHARS:,}. "
                              "Split it into parts. Nothing was processed."}
    if not text.strip():
        return 400, {"error": "No text to clean."}
    with lock:                                   # one generation at a time on the GPU
        report = clean(model, text, config, doc_id=uuid.uuid4().hex[:12])
        docs[report.doc_id] = report
        while len(docs) > KEEP_DOCS:
            docs.popitem(last=False)
    return 200, report.to_json()


def handle_apply(body):
    report = docs.get(str(body.get("doc_id", "")))
    if report is None:
        return 410, {"error": "This result expired. Click Clean it again."}
    known = {ed["id"] for _, ed in report.items}
    enabled = [i for i in body.get("enabled", []) if i in known]
    text, validation = apply_selection(report, enabled, config)
    return 200, {"text": text, "validation": validation, "enabled": enabled}


ROUTES = {"/redact": handle_redact, "/apply": handle_apply}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send(200, PAGE, "text/html; charset=utf-8")
        else:
            self.send(404, b"not found", "text/plain")

    def do_POST(self):
        route = ROUTES.get(self.path)
        if route is None:
            return self.send(404, b"not found", "text/plain")
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_CHARS * 4 + 1000:
                code, out = 413, {"error": f"Request too large; the text limit is {MAX_CHARS:,} characters."}
            else:
                code, out = route(json.loads(self.rfile.read(length)))
        except Exception as err:
            code, out = 500, {"error": f"{type(err).__name__}: {err}"}
        self.send(code, json.dumps(out).encode(), "application/json")


def main():
    global model, PAGE
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--adapter", default=str(ROOT / "adapters_best"))
    p.add_argument("--max-tokens", type=int, default=config.max_tokens)
    p.add_argument("--policy", choices=sorted(PRESETS), default="standard",
                   help="salary and exact-date handling; see redact/policy.py")
    a = p.parse_args()
    config.max_tokens = a.max_tokens
    config.policy = PRESETS[a.policy]
    from run_model import Qwen
    print("loading the model...", flush=True)
    model = Qwen(a.adapter, max_tokens=a.max_tokens)
    model("warm up")
    PAGE = (ROOT / "app.html").read_bytes()
    print(f"ready: open http://localhost:{a.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
