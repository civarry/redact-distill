"""Grade test cases written by someone else (another AI, a colleague) against the running gateway.

    .venv/bin/python tools/grade_external.py cases.jsonl            # gateway at localhost:8800
    .venv/bin/python tools/grade_external.py cases.jsonl --show-all

Each line of cases.jsonl is one object:
    {"id": "...", "category": "...", "key": "SUPPORT" | "HR", "body": {...request body...},
     "expected_status": "completed" | "needs_review" | "blocked" | "any",
     "must_not_contain": ["values that must be gone from the output"],
     "must_contain": ["text that must survive unchanged"], "why": "..."}

The request is built from "body" only; any "curl" field is for humans and is never executed.
Checks for each case:
- the case itself is valid (body fields, expectations that actually appear in the input);
- every must_not_contain value is absent from the output (a leak otherwise);
- every must_contain value is present (an over-edit otherwise);
- the status matches, when one is expected.
A blocked response returns no data, so it passes leak checks but fails must_contain.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOWED_BODY = {"request_id", "source", "policy_id", "data", "options"}
KEY_POLICIES = {"SUPPORT": {"support_default", "strict"}, "HR": {"hr_default", "feedback_default", "strict"}}


def load_keys():
    keys = {}
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                keys[k.strip()] = v.strip()
    keys.update({k: v for k, v in os.environ.items() if k.startswith("GATEWAY_DEV_")})
    return {"SUPPORT": keys.get("GATEWAY_DEV_SUPPORT_KEY"), "HR": keys.get("GATEWAY_DEV_HR_KEY")}


def all_text(data):
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        return "\n".join(all_text(v) for v in data.values())
    if isinstance(data, list):
        return "\n".join(all_text(v) for v in data)
    return ""


def case_problems(c):
    """Reasons a case can't be graded fairly. These count against the case, not the gateway."""
    p = []
    body = c.get("body")
    if not isinstance(body, dict):
        return ["no body object"]
    if set(body) - ALLOWED_BODY:
        p.append(f"unknown body fields {sorted(set(body) - ALLOWED_BODY)}")
    if "data" not in body or "source" not in body:
        p.append("body needs source and data")
    key = c.get("key")
    if key not in KEY_POLICIES:
        p.append(f"key must be SUPPORT or HR, got {key!r}")
    elif body.get("policy_id") and body["policy_id"] not in KEY_POLICIES[key] and c.get("expected_status") != "error_403":
        p.append(f"policy {body.get('policy_id')!r} is not allowed for key {key}")
    text = all_text(body.get("data", ""))
    for v in c.get("must_not_contain", []):
        if v not in text:
            p.append(f"must_not_contain {v!r} is not in the input")
    for v in c.get("must_contain", []):
        if v not in text:
            p.append(f"must_contain {v!r} is not in the input")
    if c.get("expected_status", "any") not in ("completed", "needs_review", "blocked", "any", "error_400",
                                              "error_401", "error_403", "error_413"):
        p.append(f"unknown expected_status {c.get('expected_status')!r}")
    return p


def send(url, key, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "X-API-Key": key or ""})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cases")
    ap.add_argument("--url", default="http://localhost:8800/api/v1/sanitize")
    ap.add_argument("--show-all", action="store_true")
    a = ap.parse_args()
    keys = load_keys()
    lines = [l for l in Path(a.cases).read_text().splitlines() if l.strip() and not l.strip().startswith("//")]
    rows, invalid = [], []
    for n, line in enumerate(lines, 1):
        try:
            c = json.loads(line)
        except json.JSONDecodeError as err:
            invalid.append((f"line {n}", [f"not valid JSON: {err}"]))
            continue
        cid = c.get("id", f"line {n}")
        bad = case_problems(c)
        if bad:
            invalid.append((cid, bad))
            continue
        status, resp = send(a.url, keys[c["key"]], c["body"])
        exp = c.get("expected_status", "any")
        got = resp.get("status") if status in (200, 422, 503) else f"error_{status}"
        out = all_text(resp.get("sanitized_data")) if resp.get("sanitized_data") is not None else ""
        leaks = [v for v in c.get("must_not_contain", []) if v in out]
        lost = [v for v in c.get("must_contain", []) if v not in out]
        status_ok = exp == "any" or exp == got
        ok = not leaks and not lost and status_ok
        rows.append({"id": cid, "category": c.get("category", ""), "ok": ok, "got": got, "expected": exp,
                     "leaks": leaks, "lost": lost, "out": resp.get("sanitized_data"),
                     "warnings": [w["code"] for w in resp.get("warnings", [])],
                     "reasons": [r["code"] for r in resp.get("reasons", [])], "why": c.get("why", "")})

    for r in rows:
        if r["ok"] and not a.show_all:
            continue
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"\n{mark}  {r['id']}  [{r['category']}]  status {r['got']} (expected {r['expected']})")
        if r["leaks"]:
            print(f"  LEAKED: {r['leaks']}")
        if r["lost"]:
            print(f"  OVER-EDITED (should have stayed): {r['lost']}")
        if r["reasons"] or r["warnings"]:
            print(f"  reasons {r['reasons']}  warnings {r['warnings']}")
        print(f"  output: {json.dumps(r['out'], ensure_ascii=False)[:400]}")
        if r["why"]:
            print(f"  case intent: {r['why'][:160]}")
    for cid, bad in invalid:
        print(f"\nINVALID CASE  {cid}: {'; '.join(bad)}")

    by_cat = {}
    for r in rows:
        t = by_cat.setdefault(r["category"] or "-", [0, 0])
        t[0] += r["ok"]
        t[1] += 1
    n_leak = sum(bool(r["leaks"]) for r in rows)
    n_lost = sum(bool(r["lost"]) for r in rows)
    n_status = sum(not (r["expected"] == "any" or r["expected"] == r["got"]) for r in rows)
    print(f"\n{sum(r['ok'] for r in rows)}/{len(rows)} cases passed, {len(invalid)} invalid cases skipped")
    print(f"cases with a leak: {n_leak} | with an over-edit: {n_lost} | with a status mismatch: {n_status}")
    for cat, (ok, tot) in sorted(by_cat.items()):
        print(f"  {cat:28} {ok}/{tot}")
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
