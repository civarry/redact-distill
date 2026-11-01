"""Long-document benchmark: leaks, model calls, latency and memory for each pipeline version.

Builds documents by joining labeled test complaints (5 per document, blank lines between), so
every sensitive span's position is known. Methods:

    single   the whole document in one model call (how the app first worked)
    v1       paragraph chunking, before the reliability upgrade (bench_v1/)
    v2       the current pipeline (redact/pipeline.py)

    python bench.py single v1 v2 --docs 40
"""

import argparse
import re
import json
import statistics
import time
from pathlib import Path

import mlx.core as mx

from redact.core import locate
from run_model import Qwen

ROOT = Path(__file__).resolve().parent


def build_docs(n_docs, per_doc=5, runon=False):
    refs = [json.loads(l) for l in open(ROOT / "data" / "clean" / "test.jsonl")]
    docs = []
    for d in range(n_docs):
        group = refs[d * per_doc:(d + 1) * per_doc]
        if len(group) < per_doc:
            break
        text, gold, pos = "", [], 0
        for r in group:
            if text:
                text += "\n\n"
            pos = len(text)
            text += r["raw"]
            for (s, e), ed in zip(locate(r["raw"], r["edits"]), r["edits"]):
                gold.append((s + pos, e + pos, ed["kind"]))
        if runon:
            # one unpunctuated paragraph, same length, so the labeled positions stay valid
            text = re.sub(r"[.!?]", ",", text).replace("\n\n", ", ").replace("\n", " ")
        docs.append({"text": text, "gold": gold})
    return docs


class Counting:
    """Wraps the model to count calls and generated characters."""

    def __init__(self, model):
        self.model, self.calls = model, 0

    def __call__(self, text, **kw):
        self.calls += 1
        return self.model(text, **kw)


def run_single(model, text):
    from redact.core import merge_rules, usable, locate as loc
    from redact.prompt import parse_reply
    edits = merge_rules(text, usable(text, parse_reply(model(text)) or []))
    return list(zip(loc(text, edits), edits)), {}


def run_v1(model, text):
    from bench_v1.pipeline_v1 import clean
    _, items, _ = clean(lambda t: model(t), text)
    return items, {}


def run_v2(model, text):
    from redact.pipeline import clean
    report = clean(model, text)
    return report.items, {"unchecked": len(report.unchecked), "statuses": [c.status for c in report.chunks]}


METHODS = {"single": run_single, "v1": run_v1, "v2": run_v2}


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("methods", nargs="+", choices=list(METHODS))
    p.add_argument("--docs", type=int, default=40)
    p.add_argument("--runon", action="store_true", help="strip sentence ends and paragraph breaks")
    p.add_argument("--adapter", default=str(ROOT / "adapters_best"))
    p.add_argument("--tag", default="", help="suffix for the result name, e.g. -round2")
    a = p.parse_args()
    docs = build_docs(a.docs, runon=a.runon)
    words = [len(d["text"].split()) for d in docs]
    print(f"{len(docs)} documents, words per document: median {statistics.median(words):.0f}, max {max(words)}")
    base = Qwen(a.adapter)
    base("warm up")
    out = {}
    for name in a.methods:
        model = Counting(base)
        mx.reset_peak_memory()
        gold_total = leaks = over = 0
        times, extra = [], []
        for d in docs:
            t = time.perf_counter()
            items, info = METHODS[name](model, d["text"])
            times.append(time.perf_counter() - t)
            extra.append(info)
            spans = [s for s, _ in items]
            gold_total += len(d["gold"])
            leaks += sum(not any(overlaps(g, s) for s in spans) for g in d["gold"])
            over += sum(not any(overlaps(s, g) for g in d["gold"]) for s in spans)
        res = {
            "caught_pct": round(100 * (1 - leaks / gold_total), 1), "leaked": leaks, "spans": gold_total,
            "over_edits": over, "model_calls": model.calls,
            "sec_per_doc_median": round(statistics.median(times), 2), "sec_total": round(sum(times), 1),
            "peak_memory_mb": round(mx.get_peak_memory() / 1e6),
        }
        if name == "v2":
            res["unchecked_chunks"] = sum(i.get("unchecked", 0) for i in extra)
        out[name + ("-runon" if a.runon else "") + a.tag] = res
        print(name + ("-runon" if a.runon else "") + a.tag, json.dumps(res))
    path = ROOT / "results" / "bench.json"
    prev = json.loads(path.read_text()) if path.exists() else {}
    prev.update(out)
    path.write_text(json.dumps(prev, indent=1))


if __name__ == "__main__":
    main()
