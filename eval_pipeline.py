"""Run the full pipeline on the labeled test complaints and save results in run_model.py's format,
so score.py can compare it with the bare model:

    python eval_pipeline.py && python score.py --net none results/pipeline-test.jsonl
    python eval_pipeline.py --adapter adapters_round2_best --out results/pipeline-test-round2.jsonl
"""

import json
import time
from pathlib import Path

from redact.pipeline import clean
from run_model import Qwen

ROOT = Path(__file__).resolve().parent


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", default=str(ROOT / "adapters_best"))
    ap.add_argument("--out", default=str(ROOT / "results" / "pipeline-test.jsonl"))
    ap.add_argument("--merged", help="a merged model directory (then --adapter is ignored)")
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(ROOT / "data" / "clean" / "test.jsonl")]
    model = Qwen(None, model=a.merged) if a.merged else Qwen(a.adapter)
    model("warm up")
    unchecked = 0
    with open(a.out, "w") as fh:
        for r in rows:
            t = time.perf_counter()
            rep = clean(model, r["raw"])
            ms = (time.perf_counter() - t) * 1000
            unchecked += len(rep.unchecked)
            edits = [{"kind": e["kind"], "from": e["from"], "to": e["to"]} for _, e in rep.items]
            fh.write(json.dumps({"id": r["id"], "edits": edits, "ms": round(ms), "chunks": len(rep.chunks),
                                 "status": rep.validation["status"]}) + "\n")
    print(f"{len(rows)} complaints, {unchecked} unchecked chunks")


if __name__ == "__main__":
    main()
