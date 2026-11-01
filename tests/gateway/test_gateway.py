"""Gateway tests (Phases 1 and 2). The real pipeline, policies, transform, validation and API run;
only the model is scripted (MockEngine), so no GPU is needed.

    .venv/bin/python -m pytest tests/gateway -q      (or: python -m tests.gateway.test_gateway)
"""

import contextlib
import io
import json
import sys
import traceback
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from gateway.api import create_app
from gateway.config import Settings
from gateway.engines import MockEngine
from gateway.keys import hash_key
from gateway.policies import ApiKey, PolicyError, load_organizations, load_policies, parse_policy

ROOT = Path(__file__).resolve().parents[2]
POLICIES = load_policies(ROOT / "config" / "policies")
SUPPORT_KEY, HR_KEY, STRICT_KEY = "test-support-key", "test-hr-key", "test-strict-key"
KEYS = [
    ApiKey("k-support", "org-a", hash_key(SUPPORT_KEY), "support", ["support_default", "strict"], "support_default", 2),
    ApiKey("k-hr", "org-a", hash_key(HR_KEY), "hr", ["hr_default", "feedback_default", "strict"], "hr_default", 2),
    ApiKey("k-strict", "org-b", hash_key(STRICT_KEY), "llm", ["strict", "ai_prompt"], "strict", 4),
]
NAMES = {"John Smith": "someone", "Jennifer Lee": "someone", "Maria Santos": "someone"}
RESULTS = []


def test(fn):
    def run():
        try:
            fn()
            RESULTS.append((fn.__name__, "PASS", ""))
        except Exception as err:
            RESULTS.append((fn.__name__, "FAIL", f"{err}\n{traceback.format_exc(limit=4)}"))
    run.__name__ = fn.__name__
    globals()["test_" + fn.__name__] = fn        # pytest discovers test_*
    TESTS.append(run)
    return fn


TESTS = []


def client(engine=None, settings=None, start=True):
    settings = settings or Settings(engine="mock")
    app = create_app(settings, engine=engine or MockEngine(NAMES), policies=POLICIES, keys=KEYS, start_engine=start)
    return TestClient(app)


def post(c, body, key=SUPPORT_KEY, **kw):
    headers = {"X-API-Key": key} if key else {}
    return c.post("/api/v1/sanitize", content=json.dumps(body) if not isinstance(body, (bytes, str)) else body,
                  headers={**headers, "Content-Type": "application/json", **kw.get("headers", {})})


SUPPORT_TICKET = {
    "request_id": "req_123", "source": "customer_support", "policy_id": "support_default",
    "data": {"customer_name": "John Smith", "email": "john@example.com", "priority": 2, "vip": False,
             "message": "John reported that his account was compromised. John Smith called twice."},
    "options": {"return_detection_metadata": True},
}


# ---------- API basics ----------

@test
def health_and_ready():
    with client() as c:
        assert c.get("/health").json() == {"status": "ok"}
        r = c.get("/ready")
        assert r.status_code == 200 and r.json()["engine"] == "mock", r.text


@test
def not_ready_when_engine_down():
    class Down(MockEngine):
        def start(self):
            raise RuntimeError("weights missing")

        def health_check(self):
            return False, "model failed to load"
    with client(Down(NAMES)) as c:
        assert c.get("/ready").status_code == 503
        r = post(c, SUPPORT_TICKET)
        assert r.status_code == 503 and r.json()["status"] == "blocked" and "sanitized_data" not in r.json(), r.text


@test
def structured_sync_sanitize_tokens_consistent_across_fields():
    with client() as c:
        r = post(c, SUPPORT_TICKET)
        body = r.json()
        assert r.status_code == 200 and body["status"] == "completed", r.text
        d = body["sanitized_data"]
        assert d["customer_name"] == "[PERSON_001]" and d["email"] == "[EMAIL_001]", d
        assert d["message"] == "[PERSON_001] reported that his account was compromised. [PERSON_001] called twice.", d
        assert d["priority"] == 2 and d["vip"] is False, "non-text values must pass through unchanged"
        assert body["forwardable"] is True and body["request_id"] == "req_123"
        assert r.headers["x-request-id"] == "req_123"


@test
def unstructured_text():
    with client() as c:
        r = post(c, {"source": "chat", "data": "Maria Santos can be reached at 0917 555 0142."})
        assert r.status_code == 200, r.text
        assert r.json()["sanitized_data"] == "[PERSON_001] can be reached at [PHONE_001].", r.json()


@test
def distinct_people_get_distinct_tokens():
    with client() as c:
        r = post(c, {"source": "s", "data": "John Smith escalated to Jennifer Lee. Jennifer Lee closed it."})
        assert r.json()["sanitized_data"] == "[PERSON_001] escalated to [PERSON_002]. [PERSON_002] closed it.", r.json()


@test
def preserve_structure_false_flattens():
    with client() as c:
        body = {**SUPPORT_TICKET, "options": {"preserve_structure": False}}
        d = post(c, body).json()["sanitized_data"]
        assert set(d) == {"customer_name", "email", "message"}, d


@test
def nested_structures():
    with client() as c:
        r = post(c, {"source": "s", "data": {"ticket": {"customer_name": "John Smith", "notes": ["Call John Smith back", 3]}}})
        d = r.json()["sanitized_data"]
        assert d["ticket"]["customer_name"] == "[PERSON_001]" and d["ticket"]["notes"] == ["Call [PERSON_001] back", 3], d


# ---------- input validation ----------

@test
def invalid_requests():
    with client() as c:
        assert post(c, b"{not json").status_code == 400
        assert post(c, {"data": "x"}).status_code == 400, "missing source"
        assert post(c, {"source": "s", "data": "x", "surprise": 1}).status_code == 400, "unknown field"
        assert post(c, {"source": "bad source!", "data": "x"}).status_code == 400, "invalid id characters"


@test
def oversized_inputs_rejected_not_truncated():
    s = replace(Settings(engine="mock"), max_input_chars=1000, max_body_bytes=5000, max_depth=3, max_fields=4)
    with client(settings=s) as c:
        r = post(c, {"source": "s", "data": "x" * 1001})
        assert r.status_code == 413 and "Nothing was processed" in r.json()["error"]["message"], r.text
        assert post(c, {"source": "s", "data": "y" * 6000}).status_code == 413
        assert post(c, {"source": "s", "data": {"a": {"b": {"c": {"d": {"e": "deep"}}}}}}).status_code == 413
        assert post(c, {"source": "s", "data": {f"f{i}": "v" for i in range(5)}}).status_code == 413


# ---------- authentication and policy authorization ----------

@test
def authentication_required():
    with client() as c:
        assert post(c, SUPPORT_TICKET, key=None).status_code == 401
        assert post(c, SUPPORT_TICKET, key="wrong").status_code == 401
        r = c.post("/api/v1/sanitize", json={**SUPPORT_TICKET}, headers={"Authorization": f"Bearer {SUPPORT_KEY}"})
        assert r.status_code == 200, r.text


@test
def client_cannot_pick_unauthorized_or_weaker_policy():
    with client() as c:
        r = post(c, {**SUPPORT_TICKET, "policy_id": "hr_default"})
        assert r.status_code == 403, r.text
        r = post(c, {**SUPPORT_TICKET, "policy_id": "feedback_default"}, key=STRICT_KEY)
        assert r.status_code == 403, "strict key must not downgrade to a weaker policy"


@test
def keys_config_rejects_policy_below_minimum():
    try:
        bad = ROOT / "logs" / "orgs_bad.json"
        bad.parent.mkdir(exist_ok=True)
        bad.write_text(json.dumps({"organizations": [{"org_id": "x", "api_keys": [{
            "key_id": "k", "sha256": "ab", "allowed_policies": ["support_default"], "default_policy": "support_default",
            "min_strictness": 4}]}]}))
        load_organizations(bad, POLICIES)
        raise AssertionError("weak policy accepted for a strict key")
    except PolicyError:
        pass


@test
def invalid_policy_refused():
    base = json.loads((ROOT / "config/policies/strict.json").read_text())
    for cat, act in (("SECRET", "keep"), ("EMAIL", "natural"), ("PERSON", "shred")):
        try:
            parse_policy({**base, "categories": {**base["categories"], cat: act}})
            raise AssertionError(f"{cat}={act} accepted")
        except PolicyError:
            pass


# ---------- privacy behavior and fail-closed ----------

@test
def rules_only_field_keeps_technical_text_and_skips_model():
    seen = []

    class Spy(MockEngine):
        def run(self, text, max_tokens=None):
            seen.append(text)
            return super().run(text, max_tokens)
    with client(Spy(NAMES)) as c:
        r = post(c, {"source": "s", "data": {
            "message": "Login fails for John Smith.",
            "error_log": "AuthError at line 42: user admin_mike rejected, password=Hunter2!x, from 10.0.0.7"}})
        d = r.json()["sanitized_data"]
        assert d["error_log"] == "AuthError at line 42: user [USERNAME_001] rejected, password=[SECRET], from [IP]", d
        assert not any("AuthError" in s for s in seen), "rules_only text was sent to the model"


@test
def model_failure_blocks_with_no_data():
    with client(MockEngine(NAMES, fail=True)) as c:
        r = post(c, SUPPORT_TICKET)
        body = r.json()
        assert r.status_code == 422 and body["status"] == "blocked", r.text
        assert body["sanitized_data"] is None and body["forwardable"] is False
        assert body["reasons"][0]["code"] == "incomplete_processing"


@test
def unreadable_model_reply_blocks():
    class Garbage(MockEngine):
        def run(self, text, max_tokens=None):
            return "I cannot help with that.", "stop"
    with client(Garbage(NAMES)) as c:
        r = post(c, {"source": "s", "data": "John Smith wrote this message about his manager and the team."})
        assert r.status_code == 422 and r.json()["sanitized_data"] is None, r.text


@test
def time_limit_blocks():
    with client(settings=replace(Settings(engine="mock"), max_seconds=-1)) as c:
        r = post(c, SUPPORT_TICKET)
        assert r.status_code == 422 and r.json()["reasons"][0]["code"] == "incomplete_processing", r.text


@test
def strict_policy_blocks_on_warnings():
    with client() as c:
        r = post(c, {"source": "s", "data": "I am the only female engineer and have been here 11 years here."},
                 key=STRICT_KEY)
        body = r.json()
        assert r.status_code == 422 and body["status"] == "blocked" and body["sanitized_data"] is None, r.text
        assert any(x["code"] == "review_required" for x in body["reasons"])


@test
def hr_policy_holds_for_review_without_forwarding():
    with client() as c:
        r = post(c, {"source": "hr", "data": "Maria Santos is the only nurse on nights and she reports to the Head of Nursing."},
                 key=HR_KEY)
        body = r.json()
        assert r.status_code == 200 and body["status"] == "needs_review", r.text
        assert body["forwardable"] is False and "[PERSON_001]" in body["sanitized_data"]


@test
def feedback_policy_uses_natural_edits():
    with client() as c:
        r = post(c, {"source": "fb", "policy_id": "feedback_default",
                     "data": "My manager Jennifer Lee yelled again. Email me at a.b@corp.example.com"}, key=HR_KEY)
        assert r.json()["sanitized_data"] == "My manager someone yelled again. Email me at [EMAIL]", r.json()


@test
def detections_metadata_has_no_original_values():
    with client() as c:
        body = post(c, SUPPORT_TICKET).json()
        dump = json.dumps(body["detections"]) + json.dumps(body["warnings"]) + json.dumps(body["reasons"])
        for raw in ("John", "Smith", "john@example.com"):
            assert raw not in dump, f"{raw!r} leaked into metadata"


@test
def logs_contain_no_pii():
    import logging
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    lg = logging.getLogger("gateway")
    lg.addHandler(handler)
    try:
        with client() as c:
            post(c, SUPPORT_TICKET)
            post(c, {**SUPPORT_TICKET, "policy_id": "hr_default"})
        with client(MockEngine(NAMES, fail=True)) as c:
            post(c, SUPPORT_TICKET)
    finally:
        lg.removeHandler(handler)
    out = buf.getvalue()
    assert "sanitized" in out and "forbidden" in out
    for raw in ("John", "Smith", "john@example.com", "compromised"):
        assert raw not in out, f"{raw!r} found in logs"


@test
def plain_name_field_is_declared():
    with client() as c:
        r = post(c, {"source": "s", "data": {"customer": {"name": "Fictional Leo Tan", "notes": "Leo Tan called"}}})
        d = r.json()["sanitized_data"]["customer"]
        assert d["name"] == "[PERSON_001]", d


@test
def feedback_warnings_go_to_the_writer_not_a_reviewer():
    with client() as c:
        r = post(c, {"source": "fb", "policy_id": "feedback_default",
                     "data": "I'm the only nurse on the night shift and the workload is unfair."}, key=HR_KEY)
        body = r.json()
        assert r.status_code == 200 and body["status"] == "completed", r.text
        assert any(w["code"] == "combination" for w in body["warnings"]), "the writer must still see the warning"
        assert "the only nurse on the night shift" in body["sanitized_data"], "the detail is the complaint; kept"


@test
def obfuscated_pii_caught_in_fields_and_technical_text():
    zw = "\u200b"
    with client() as c:
        r = post(c, {"source": "s", "data": {
            "message": f"Reach me at 0917{zw}555{zw}0142 or ｊｏｈｎ＠ｅｘａｍｐｌｅ．ｃｏｍ.",
            "error_log": f"login failed, pass{zw}word=Hunt\u00ader2!x for ｊｏｈｎ＠ｅｘａｍｐｌｅ．ｃｏｍ"}})
        d = r.json()["sanitized_data"]
        dump = json.dumps(d, ensure_ascii=False)
        for leak in ("0917", "555", "ｊｏｈｎ", "Hunt"):
            assert leak not in dump, (leak, d)
        assert zw not in dump and "\u00ad" not in dump, "invisible characters must not reach the output"


@test
def residual_pii_blocks():
    # The registry knows "Mark Tan" but deliberately skips "Mark" at a sentence start (it could be
    # the verb). The final validation still finds the registered name, so delivery is blocked.
    with client(MockEngine({"Mark Tan": "someone"})) as c:
        r = post(c, {"source": "s", "data": "Mark Tan runs payroll for the whole region. Mark said no again."})
        body = r.json()
        assert r.status_code == 422 and body["sanitized_data"] is None, r.text
        assert body["reasons"][0]["code"] == "residual_pii" and body["reasons"][0]["categories"] == ["PERSON"], body


if __name__ == "__main__":
    for t in TESTS:
        t()
    for name, status, detail in RESULTS:
        print(f"{status}  {name}")
        if detail:
            print("      " + detail.strip().replace("\n", "\n      "))
    failed = sum(s == "FAIL" for _, s, _ in RESULTS)
    print(f"\n{len(RESULTS) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
