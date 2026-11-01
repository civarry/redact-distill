"""Run the full pipeline on the labeled test complaints and save results in run_model.py's format,
so score.py can compare it with the bare model:

    python eval_pipeline.py && python score.py --net none results/pipeline-test.jsonl
"""

import json
import time
from pathlib import Path

from redact.pipeline import clean
from run_model import Qwen

ROOT = Path(__file__).resolve().parent


def main():
    rows = [json.loads(l) for l in open(ROOT / "data" / "clean" / "test.jsonl")]
    model = Qwen(str(ROOT / "adapters_best"))
    model("warm up")
    unchecked = 0
    with open(ROOT / "results" / "pipeline-test.jsonl", "w") as fh:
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
