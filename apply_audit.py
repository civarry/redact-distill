"""Apply an auditor's verdicts to a generated batch, after checking each correction.

A correction is accepted only if the employee's raw text stays byte-identical and the corrected
marks pass the same rules the validator uses. Accepted results go to data/final/<batch>.jsonl,
which is what validate.py --final reads.

    python apply_audit.py train_03 --check      # report problems, write nothing
    python apply_audit.py train_03              # write data/final/train_03.jsonl
    python apply_audit.py --all                 # every batch that has an audit file
    python apply_audit.py train_03 --round2     # second pass: data/audit2 on top of data/final -> data/final2
"""

import argparse
import json
import sys
from pathlib import Path

from redact.core import parse, problems

ROOT = Path(__file__).resolve().parent


def apply_batch(name, check_only, src="gen", audit_dir="audit", dest_dir="final"):
    gen = [json.loads(l) for l in (ROOT / "data" / src / f"{name}.jsonl").read_text().splitlines() if l.strip()]
    audit_path = ROOT / "data" / audit_dir / f"{name}.jsonl"
    audit = {}
    for l in audit_path.read_text().splitlines():
        if l.strip():
            a = json.loads(l)
            audit[a["id"]] = a
    out, errors, counts = [], [], {"ok": 0, "fix": 0, "drop": 0, "unaudited": 0}
    for rec in gen:
        a = audit.get(rec["id"])
        if a is None:
            counts["unaudited"] += 1
            errors.append(f"{rec['id']}: no verdict")
            out.append(rec)
            continue
        v = a.get("verdict")
        if v == "drop":
            counts["drop"] += 1
            continue
        if v == "fix":
            try:
                raw_old, _ = parse(rec["marked"])
                raw_new, edits = parse(a["marked"])
            except Exception as err:
                errors.append(f"{rec['id']}: correction doesn't parse: {err}")
                out.append(rec)
                continue
            if raw_new != raw_old:
                pos = next((i for i, (x, y) in enumerate(zip(raw_old, raw_new)) if x != y), min(len(raw_old), len(raw_new)))
                errors.append(f"{rec['id']}: raw text changed near: {raw_old[max(0, pos - 20):pos + 20]!r}")
                out.append(rec)
                continue
            bad = problems(raw_new, edits)
            if bad:
                errors.append(f"{rec['id']}: correction breaks rules: {'; '.join(bad)}")
                out.append(rec)
                continue
            counts["fix"] += 1
            out.append({**rec, "marked": a["marked"], "audit": (rec.get("audit", "") + " | " + a.get("why", "")).strip(" |")})
            continue
        counts["ok"] += 1
        out.append(rec)
    print(f"{name}: {counts}")
    for e in errors:
        print("  FAIL", e)
    if not check_only:
        dest = ROOT / "data" / dest_dir / f"{name}.jsonl"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("".join(json.dumps(r) + "\n" for r in out))
    return not errors


def main():
    p = argparse.ArgumentParser()
    p.add_argument("batch", nargs="?")
    p.add_argument("--check", action="store_true")
    p.add_argument("--all", action="store_true")
    p.add_argument("--round2", action="store_true", help="apply data/audit2 on top of data/final, into data/final2")
    a = p.parse_args()
    stage = ("final", "audit2", "final2") if a.round2 else ("gen", "audit", "final")
    names = sorted(f.stem for f in (ROOT / "data" / stage[1]).glob("*.jsonl")) if a.all else [a.batch]
    ok = all([apply_batch(n, a.check, *stage) for n in names])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
