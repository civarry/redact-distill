"""Check generated complaints and collect the good ones into data/clean/<split>.jsonl.

Rejects: malformed markup, edits that break the rules, profanity left unmarked, contact details
left unmarked, a mismatch between the card and the line. Lists unmarked capitalized words so a
reviewer can look for missed names (these are not rejected: most are brands or sentence starts).

    python validate.py train
    python validate.py pilot --show 5
"""

import argparse
import collections
import json
import re
import sys
from pathlib import Path

from redact.core import apply, parse, problems, regex_contacts

ROOT = Path(__file__).resolve().parent
PROFANITY = re.compile(
    r"\b(fuck\w*|f\*+k?\w*|effing|shit\w*|sh\*t\w*|bullshit|bitch\w*|asshole\w*|dick\w*|piss\w*|"
    r"bastard\w*|wtf|stfu|motherf\w*)\b", re.I)
COMMON_CAPS = set("""I I'm I've I'd I'll Monday Tuesday Wednesday Thursday Friday Saturday Sunday January
February March April May June July August September October November December HR IT OT PTO CEO
COO CFO VP QA OK AM PM""".split())


def check_line(rec, cards):
    raw, edits = parse(rec["marked"])
    reasons = problems(raw, edits)
    marked_spans = [(m.start(), m.end()) for m in re.finditer(r"\[\[[^\]]+\]\]", rec["marked"])]

    def outside(text_pat):
        bare = rec["marked"]
        for s, e in reversed(marked_spans):
            bare = bare[:s] + " " * (e - s) + bare[e:]
        return [m.group(0) for m in text_pat.finditer(bare)]

    left = outside(PROFANITY)
    if left:
        reasons.append(f"profanity not marked: {left}")
    out = apply(raw, edits)
    contacts = [ed["from"] for _, _, ed in regex_contacts(out)]
    if contacts:
        reasons.append(f"contact not marked: {contacts}")
    if rec["id"] not in cards:
        reasons.append("id has no scenario card")
    elif cards[rec["id"]]["edits"] == "none" and edits:
        reasons.append("card says no edits, but the line has marks")
    suspects = [w for w in outside(re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b"))
                if w not in COMMON_CAPS]
    return raw, edits, out, reasons, suspects


def main():
    p = argparse.ArgumentParser()
    p.add_argument("split")
    p.add_argument("--show", type=int, default=0, help="print this many cleaned examples")
    p.add_argument("--final", action="store_true", help="read audited batches (data/final2, data/final) when present")
    a = p.parse_args()
    cards = {}
    for f in sorted((ROOT / "data" / "scenarios").glob(f"{a.split}_*.json")):
        cards.update({c["id"]: c for c in json.loads(f.read_text())})
    good, bad, kinds, suspects_all, seen = [], [], collections.Counter(), collections.Counter(), set()
    sources = collections.Counter()
    for g in sorted((ROOT / "data" / "gen").glob(f"{a.split}_*.jsonl")):
        # Use the most-audited copy of each batch: role pass, then first audit, then as written.
        f = g
        if a.final:
            f = next((ROOT / "data" / d / g.name for d in ("final2", "final")
                      if (ROOT / "data" / d / g.name).exists()), g)
        sources[f.parent.name] += 1
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                raw, edits, out, reasons, suspects = check_line(rec, cards)
            except Exception as err:          # malformed JSON or markup
                bad.append((f"{f.name}:{n}", [str(err)]))
                continue
            if rec["id"] in seen:
                reasons.append("duplicate id")
            seen.add(rec["id"])
            if reasons:
                bad.append((rec["id"], reasons))
                continue
            kinds.update(e["kind"] for e in edits)
            suspects_all.update(suspects)
            good.append({"id": rec["id"], "card": cards[rec["id"]], "raw": raw, "edits": edits, "reference": out})

    out_dir = ROOT / "data" / "clean"
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"{a.split}.jsonl", "w") as fh:
        for g in good:
            fh.write(json.dumps(g) + "\n")
    missing = sorted(set(cards) - seen)
    print(f"{a.split}: {len(good)} good, {len(bad)} rejected, {len(missing)} cards not written yet | batches from {dict(sources)}")
    print("edits by kind:", dict(kinds), f"| clean texts (no edits): {sum(not g['edits'] for g in good)}")
    words = [len(g["raw"].split()) for g in good]
    if words:
        print(f"words per complaint: min {min(words)}, median {sorted(words)[len(words)//2]}, max {max(words)}")
    for rid, reasons in bad[:20]:
        print(f"  REJECT {rid}: {'; '.join(reasons)}")
    if suspects_all:
        print("unmarked capitalized words (review for missed names):",
              ", ".join(f"{w}×{c}" for w, c in suspects_all.most_common(40)))
    for g in good[:a.show]:
        print(f"\n--- {g['id']} ({g['card']['industry']}; {g['card']['style']})\nRAW: {g['raw']}\nOUT: {g['reference']}")
        for e in g["edits"]:
            print(f"   {e['kind']:8} {e['from']!r} -> {e['to']!r}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
