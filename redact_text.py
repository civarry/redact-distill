"""Try the trained model on your own text.

    python redact_text.py "my manager John yelled at me in front of the Cebu team"
    python redact_text.py                 # interactive: type or paste, blank line to run, Ctrl-D to quit
    python redact_text.py --file note.txt

Prints the cleaned text and every edit, so you can see exactly what changed.
"""

import argparse
import sys
from pathlib import Path

from redact.pipeline import Config, clean
from redact.policy import PRESETS
from run_model import Qwen

ROOT = Path(__file__).resolve().parent


def show(model, raw, policy="standard"):
    rep = clean(model, raw, Config(policy=PRESETS[policy]))
    v = rep.validation
    print(f"\n{rep.text}\n")
    for _, e in rep.items:
        tag = {"rule": " [rule]", "registry": " [repeat]"}.get(e.get("source"), "")
        big = " [LARGE]" if e.get("large") else ""
        print(f"  {e['kind']:8} {e['from']!r} -> {e['to']!r}{tag}{big}")
    if not rep.items:
        print("  no edits")
    bad = rep.unchecked
    print(f"\n  status: {v['status']} | {len(rep.chunks)} parts, {len(bad)} unchecked | {rep.model_ms:.0f} ms in the model")
    for c in bad:
        print(f"  UNCHECKED {c.chunk_id} ({c.status}): {c.error}")
    for d in v["direct"]:
        print(f"  WARNING still identifying: {d['text']!r}")
    if v["combination"]:
        print(f"  WARNING {v['combination']['message']}")
    for n in v["likely_names"]:
        print(f"  WARNING likely name: {n['message']}")
    if v["possible_names"]:
        print("  review: capitalized words left: " + ", ".join(p["text"] for p in v["possible_names"]))
    print()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("text", nargs="?")
    p.add_argument("--file")
    p.add_argument("--adapter", default=str(ROOT / "adapters_best"))
    p.add_argument("--policy", choices=sorted(PRESETS), default="standard")
    a = p.parse_args()
    model = Qwen(a.adapter)
    if a.text or a.file:
        show(model, a.text if a.text else Path(a.file).read_text().strip(), a.policy)
        return
    print("Type or paste feedback, then a blank line to run it. Ctrl-D to quit.")
    lines = []
    for line in sys.stdin:
        if line.strip():
            lines.append(line.rstrip("\n"))
        elif lines:
            show(model, "\n".join(lines), a.policy)
            lines = []
    if lines:
        show(model, "\n".join(lines), a.policy)


if __name__ == "__main__":
    main()
