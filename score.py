"""Score answers against the labeled reference.

    python score.py results/qwen-test.jsonl results/qwen-trained-test.jsonl
    python score.py --floor          # what "change nothing" and "perfect" score, to calibrate

Leak: a labeled span the answer didn't touch. This is the number that matters most.
Over-edit: an answer edit that touches no labeled span (e.g. redacting "mark the box").
Exact: the final text equals the reference text, character for character.
Unusable edits (not found in the text, or breaking the rules) are dropped, as the tool would.
"""

import argparse
import collections
import json
import statistics
import sys
from pathlib import Path

from redact.core import KINDS, apply, locate, merge_contacts, merge_rules, usable

ROOT = Path(__file__).resolve().parent


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def score_one(ref, pred_edits, net="contacts"):
    raw = ref["raw"]
    gold = list(zip(locate(raw, ref["edits"]), ref["edits"]))
    readable = pred_edits is not None
    pred = usable(raw, pred_edits or [])
    dropped = len(pred_edits or []) - len(pred)
    if net == "contacts":
        pred = merge_contacts(raw, pred)
    elif net == "rules":
        pred = merge_rules(raw, pred)       # contacts + profanity net
    spans = locate(raw, pred)
    leaks = [(e["kind"], e["from"]) for s, e in gold if not any(overlaps(s, p) for p in spans)]
    over = [e["from"] for p, e in zip(spans, pred) if not any(overlaps(p, s) for s, _ in gold)]
    return {"readable": readable, "dropped": dropped, "gold": [e["kind"] for _, e in gold], "leaks": leaks,
            "over": over, "exact": apply(raw, pred) == ref["reference"], "clean": not gold,
            "untouched": not pred}


def report(name, refs, preds, ms=None, net="contacts"):
    rs = [score_one(refs[i], preds.get(i), net) for i in refs]
    gold = collections.Counter(k for r in rs for k in r["gold"])
    leak = collections.Counter(k for r in rs for k, _ in r["leaks"])
    total_gold, total_leak = sum(gold.values()), sum(leak.values())
    clean = [r for r in rs if r["clean"]]
    print(f"\n== {name}  ({len(rs)} complaints, {total_gold} labeled spans)")
    print(f"  caught            {100 * (1 - total_leak / max(total_gold, 1)):5.1f}%   "
          f"({total_leak} leaked)")
    print("  caught by kind    " + "  ".join(
        f"{k} {100 * (1 - leak[k] / gold[k]):.0f}% ({gold[k]})" for k in KINDS if gold[k]))
    print(f"  fully safe        {100 * sum(not r['leaks'] for r in rs) / len(rs):5.1f}%   (no leak at all)")
    print(f"  over-edits        {sum(len(r['over']) for r in rs)}   "
          f"in {sum(bool(r['over']) for r in rs)} complaints")
    print(f"  clean left alone  {sum(r['untouched'] for r in clean)}/{len(clean)}")
    print(f"  exact match       {100 * sum(r['exact'] for r in rs) / len(rs):5.1f}%")
    print(f"  unreadable reply  {sum(not r['readable'] for r in rs)}   dropped edits {sum(r['dropped'] for r in rs)}")
    if ms:
        q = statistics.quantiles(ms, n=10)
        print(f"  time per text     median {statistics.median(ms):.0f} ms, p90 {q[-1]:.0f} ms")
    top = collections.Counter(f for r in rs for f in r["over"]).most_common(8)
    if top:
        print("  most over-edited  " + ", ".join(f"{w!r}×{c}" for w, c in top))
    return rs


def main():
    p = argparse.ArgumentParser()
    p.add_argument("results", nargs="*")
    p.add_argument("--split", default="test")
    p.add_argument("--floor", action="store_true")
    p.add_argument("--net", choices=["none", "contacts", "rules"], default="contacts",
                   help="rule safety net added to every answer (default: contacts only)")
    a = p.parse_args()
    refs = {r["id"]: r for r in map(json.loads, open(ROOT / "data" / "clean" / f"{a.split}.jsonl"))}
    if a.floor:
        report(f"change nothing (net: {a.net})", refs, {i: [] for i in refs}, net=a.net)
        report("perfect (the reference itself)", refs, {i: r["edits"] for i, r in refs.items()})
    for path in a.results:
        rows = {r["id"]: r for r in map(json.loads, open(path)) if r["id"] in refs}
        missing = len(refs) - len(rows)
        sub = {i: refs[i] for i in rows}
        report(Path(path).stem + (f"  [{missing} not run yet]" if missing else ""), sub,
               {i: r["edits"] for i, r in rows.items()}, [r["ms"] for r in rows.values() if "ms" in r], a.net)
    return 0


if __name__ == "__main__":
    sys.exit(main())
