"""Regression tests for the pipeline, with mocked model replies (no GPU).

    python -m tests.test_pipeline

Each test reproduces a failure found in the architecture audit; every one of them failed (or
could not run) against the code before the upgrade.
"""

import json
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from redact.core import apply_at
from redact.pipeline import Config, apply_selection, chunks, clean
from redact.policy import PRESETS

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def test(fn):
    try:
        fn()
        RESULTS.append((fn.__name__, "PASS", ""))
    except Exception as err:
        RESULTS.append((fn.__name__, "FAIL", f"{err}\n{traceback.format_exc(limit=3)}"))
    return fn


class Stub:
    """A fake model. answer(text, max_tokens) returns (reply, finish_reason)."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def run(self, text, max_tokens=None):
        self.calls.append((text, max_tokens))
        out = self.answer(text, max_tokens)
        return out if isinstance(out, tuple) else (out, "stop")


def edits(*triples):
    return json.dumps({"edits": [{"kind": k, "from": f, "to": t} for k, f, t in triples]})


def names_in(text, mapping):
    """A stub that removes the given names at every occurrence in the chunk it sees, longest
    match first and without overlaps, like a well-behaved model reply."""
    taken, found = [], []
    for f in sorted(mapping, key=len, reverse=True):
        k, to = mapping[f]
        for m in re.finditer(rf"(?<!\w){re.escape(f)}(?!\w)", text):
            if not any(m.start() < b and a < m.end() for a, b in taken):
                taken.append(m.span())
                found.append((m.start(), (k, f, to)))
    return edits(*[x for _, x in sorted(found)])


NONE = Stub(lambda t, m: '{"edits": []}')


# 1. Document over 20,000 characters is fully processed (no silent truncation)
@test
def t01_long_document_fully_processed():
    para = "The schedule changes every week and nobody tells us anything until the night before. " * 12
    doc = "\n\n".join([para] * 25) + "\n\nEmail me at leak.test@example.com"
    assert len(doc) > 20000, len(doc)
    rep = clean(NONE, doc)
    assert "leak.test@example.com" not in rep.text, "email past 20,000 chars survived"
    covered = sum(e - s for s, e in chunks(doc))
    assert rep.chunks[-1].end == len(doc.rstrip()), "last chunk does not reach the end"
    assert covered >= len(doc.replace("\n\n", "")) * 0.99


@test
def t01b_app_rejects_oversize_instead_of_truncating():
    import app
    status, body = app.handle_redact({"text": "x" * (app.MAX_CHARS + 1)})
    assert status == 413 and "error" in body, (status, body)


# 2. Sensitive values partially overlapping model detections
@test
def t02_partial_overlap_card_number():
    doc = "Her card number is 4111 1111 1111 1111 ok"
    rep = clean(Stub(lambda t, m: edits(("detail", "card number is 4111", "card"))), doc)
    assert not re.search(r"\d{4}", rep.text), rep.text


@test
def t02b_partial_overlap_email_and_secret():
    doc = "Write to ana.cruz@corp.example.com today. password: Hunter2!x and more"
    rep = clean(Stub(lambda t, m: edits(("name", "ana", "someone"), ("detail", "password: Hunter2", "a password"))), doc)
    assert "ana.cruz" not in rep.text and "corp.example" not in rep.text and "Hunter2" not in rep.text, rep.text


@test
def t02c_model_edit_covering_rule_hit_keeps_model_wording():
    doc = "Anyway this bullshit schedule from Ward 3 again."
    rep = clean(Stub(lambda t, m: edits(("place", "this bullshit schedule from Ward 3", "this schedule"))), doc)
    assert rep.text == "Anyway this schedule again.", rep.text


# 3. Malformed model JSON
@test
def t03_malformed_json_is_retried_then_unchecked():
    stub = Stub(lambda t, m: "Sure! Here are the edits: name John")
    rep = clean(stub, "My manager John yells at us.")
    c = rep.chunks[0]
    # one retry, on the chunk split in two (greedy decoding would repeat the same broken reply)
    assert len(stub.calls) == 3 and stub.calls[0][0] == "My manager John yells at us.", stub.calls
    assert c.status == "unreadable" and c.unchecked and c.error, (c.status, c.error)
    assert rep.validation["status"] == "unchecked"
    assert rep.validation["unchecked_chunks"][0]["chunk_id"] == c.chunk_id


@test
def t03b_retry_recovers():
    doc = "My manager John yells at us."
    rep = clean(Stub(lambda t, m: "garbage" if t == doc else names_in(t, {"John": ("name", "")})), doc)
    assert rep.chunks[0].status == "success" and rep.text == "My manager yells at us.", rep.text


# 4. Truncated model response
@test
def t04_truncated_reply_keeps_complete_edits_and_flags_chunk():
    cut = '{"edits": [{"kind": "name", "from": "Ana", "to": "someone"}, {"kind": "name", "from": "Be'
    stub = Stub(lambda t, m: (cut, "length"))
    rep = clean(stub, "Ana and Ben argued again.")
    c = rep.chunks[0]
    assert [x[1] for x in stub.calls] == [600, 1200], "retry should double the token limit"
    assert c.status == "truncated" and c.truncated and c.unchecked
    assert "Ana" not in rep.text, "complete edit before the cut was lost"
    assert rep.validation["status"] == "unchecked"


@test
def t04b_complete_json_at_limit_is_fine():
    rep = clean(Stub(lambda t, m: (edits(("name", "Ana", "Someone")), "length")), "Ana left.")
    assert rep.chunks[0].status == "success"


# 5. Long paragraphs without punctuation
@test
def t05_runon_paragraph_is_split():
    runon = " ".join(["we work late and nobody pays us"] * 57)
    cs = chunks(runon)
    sizes = [len(runon[s:e].split()) for s, e in cs]
    assert len(cs) >= 3 and max(sizes) <= 150, sizes
    assert "".join(runon[s:e] for s, e in cs).replace(" ", "") == runon.replace(" ", ""), "text lost"


@test
def t05b_no_boundary_at_all_hard_split_keeps_offsets():
    blob = " ".join(f"w{i}" for i in range(400))
    cs = chunks(blob, Config(max_words=100))
    assert [len(blob[s:e].split()) for s, e in cs] == [100, 100, 100, 100]
    assert all(blob[s:e].split()[0].startswith("w") for s, e in cs)


@test
def t05c_hard_split_avoids_cutting_a_name():
    words = ["x"] * 99 + ["Jennifer", "Lee"] + ["y"] * 50
    blob = " ".join(words)
    cs = chunks(blob, Config(max_words=100))
    assert not any(blob[s:e].endswith("Jennifer") for s, e in cs), [blob[s:e][-20:] for s, e in cs]


# 6. Repeated full names across paragraphs
@test
def t06_full_name_repeated_in_other_paragraph():
    doc = ("Jennifer Lee is my manager and she yells at the whole team almost every single morning.\n\n"
           "Today Jennifer Lee yelled again in the huddle.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "Jennifer Lee", "")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert "Jennifer" not in rep.text and "Lee" not in rep.text, rep.text
    ents = [e for e in rep.registry.entities if e.type == "name"]
    assert len(ents) == 1 and len(ents[0].occurrences) == 2 and len(ents[0].chunk_ids) == 2


# 7. First-name references after full-name detection
@test
def t07_first_name_alias():
    doc = ("Jennifer Lee is my manager. She is strict.\n\n"
           "Jennifer asked me to work overtime. My manager also shared my salary information.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "Jennifer Lee", "")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert "Jennifer" not in rep.text, rep.text
    assert "My manager also shared" in rep.text, "role mention must stay"
    person = [e for e in rep.registry.entities if e.type == "name"][0]
    assert person.canonical == "Jennifer Lee" and "Jennifer" in person.aliases
    assert {o.text for o in person.occurrences} == {"Jennifer Lee", "Jennifer"}


# 8. Ambiguous names: Mark versus mark
@test
def t08_mark_versus_mark():
    doc = ("Mark Tan keeps changing our shifts.\n\n"
           "Mark the box before you leave. Please mark it as urgent. I told Mark already.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "Mark Tan", "Someone")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert "Mark the box" in rep.text, "sentence-start verb was redacted"
    assert "mark it as urgent" in rep.text, "lowercase verb was redacted"
    assert "told Mark" not in rep.text, "mid-sentence name was not redacted: " + rep.text


# 9. Multiple people sharing the same first name
@test
def t09_shared_first_name_not_merged():
    doc = ("Jennifer Lee runs payroll. Jennifer Cruz runs the warehouse.\n\n"
           "Jennifer said the forms are late again and that it is our fault, which it is not.")
    rep = clean(Stub(lambda t, m: names_in(t, {"Jennifer Lee": ("name", "someone"),
                                               "Jennifer Cruz": ("name", "someone"),
                                               "Jennifer": ("name", "someone")})), doc)
    people = {e.canonical: e for e in rep.registry.entities if e.type == "name"}
    assert "Jennifer Lee" in people and "Jennifer Cruz" in people, list(people)
    assert "Jennifer" not in people["Jennifer Lee"].aliases and "Jennifer" not in people["Jennifer Cruz"].aliases
    bare = people.get("Jennifer")
    assert bare is not None and bare.confidence == "ambiguous", "bare name must stay unlinked"
    assert "Jennifer" not in rep.text, rep.text


@test
def t09b_same_first_name_different_surname_undetected():
    doc = "Jennifer Lee is fair.\n\nBut Jennifer Santos takes credit for my work."
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "Jennifer Lee", "Someone")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert "Santos" not in rep.text and "Jennifer" not in rep.text, rep.text
    other = [e for e in rep.registry.entities if "Santos" in e.canonical]
    assert other and other[0].confidence == "unverified", "different person must not be linked"


# 10. Contextual identifiers spread across paragraphs
@test
def t10_context_risk_across_paragraphs():
    doc = ("I am the only female security analyst on the team.\n\n"
           "I have been doing this for seven years here.\n\n"
           "I report directly to the VP of Infrastructure.")
    rep = clean(NONE, doc)
    v = rep.validation
    kinds = set(v["combination"]["kinds"])
    assert {"unique role", "tenure", "reporting line"} <= kinds, kinds
    assert v["status"] == "review"
    assert not v["direct"], "context risks must be reported apart from direct PII"


@test
def t10b_project_name_is_organizational_not_pii():
    rep = clean(NONE, "We moved the release for Project Orion again.")
    v = rep.validation
    assert v["organizational"] and v["organizational"][0]["category"] == "project name"
    assert not v["direct"] and "Project Orion" in rep.text, "policy: project names are not removed"


# 11. Excessively large model-generated edits
@test
def t11_large_edit_flagged_not_dropped():
    sentence = "The forklift brake failed twice this week and nobody from maintenance came to look at it."
    doc = "My shift lead ignores safety reports. " + sentence
    rep = clean(Stub(lambda t, m: edits(("detail", sentence, "recently"))), doc)
    big = [ed for _, ed in rep.items if ed.get("large")]
    assert big and big[0]["from"] == sentence, "large edit missing or not flagged"
    assert rep.validation["large_edits"] and rep.validation["status"] == "review"


# 12. Final validation detecting remaining PII
@test
def t12_validation_finds_residue_when_writer_unticks():
    doc = "My manager Jennifer Lee shouts. Call 0917 555 0142."
    rep = clean(Stub(lambda t, m: edits(("name", "Jennifer Lee", ""))), doc)
    phone = [ed["id"] for _, ed in rep.items if ed["kind"] == "contact"]
    keep = [ed["id"] for _, ed in rep.items if ed["kind"] != "name"]
    text, v = apply_selection(rep, keep)
    assert "Jennifer Lee" in text
    assert any(w.get("entity_id") for w in v["direct"]), v["direct"]
    text2, v2 = apply_selection(rep, [i for i in keep if i not in phone])
    assert any(w["category"] == "direct PII" and "0917" in w["text"] for w in v2["direct"]), v2["direct"]


@test
def t12b_validation_never_claims_anonymity():
    rep = clean(NONE, "The schedule changes every week.")
    assert rep.validation["status"] == "checks_passed" and "does not guarantee" in rep.validation["note"]


# 13. Python and JavaScript redaction consistency
@test
def t13_frontend_has_no_redaction_algorithm():
    html = (ROOT / "app.html").read_text()
    assert "/apply" in html, "page must ask the server to apply selections"
    for marker in ("s -= 2", "s -= 1", "raw.slice(pos, s)"):
        assert marker not in html, f"page reimplements redaction ({marker!r})"


@test
def t13b_apply_endpoint_matches_backend():
    import app
    doc = "My manager, Jennifer Lee, yells. Call 0917 555 0142 or mail jl@corp.example.com."
    app.model = Stub(lambda t, m: edits(("name", "Jennifer Lee", "")))
    status, red = app.handle_redact({"text": doc})
    assert status == 200, red
    ids = [e["id"] for e in red["edits"]]
    for keep in (ids, ids[1:], ids[:1], []):
        status, out = app.handle_apply({"doc_id": red["doc_id"], "enabled": keep})
        expected = apply_at(doc, [((e["start"], e["end"]), e) for e in red["edits"] if e["id"] in keep])
        assert status == 200 and out["text"] == expected, (keep, out.get("text"), expected)


@test
def t13c_page_script_parses():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not installed: cannot syntax-check the page script")
    js = re.search(r"<script>([\s\S]*)</script>", (ROOT / "app.html").read_text()).group(1)
    tmp = ROOT / "logs" / "page_check.js"
    tmp.parent.mkdir(exist_ok=True)
    tmp.write_text(js)
    r = subprocess.run([node, "--check", str(tmp)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# 14. Failed chunk processing prevents silent successful output
@test
def t14_failed_chunk_blocks_success():
    def ans(t, m):
        if "Ward" in t:
            raise RuntimeError("GPU out of memory")
        return edits(("name", "Ana", "Someone")) if "Ana" in t else '{"edits": []}'
    doc = "Ana covered my shift.\n\nThe nurse on Ward 3B, Rodel, shouted at me."
    rep = clean(Stub(ans), doc)
    bad = [c for c in rep.chunks if c.unchecked]
    assert len(bad) == 1 and bad[0].status == "failed" and "GPU" in bad[0].error
    assert rep.validation["status"] == "unchecked"
    import app
    app.model = Stub(ans)
    status, body = app.handle_redact({"text": doc})
    assert status == 200 and body["status"] == "unchecked" and body["validation"]["unchecked_chunks"], body["status"]


# Malformed JSON mid-reply (seen on the real model): split retry, salvage, never silent
@test
def t16_malformed_midreply_split_retry_recovers():
    broken = ('{"edits": [{"kind": "name", "from": "Rhodora", "to": "Someone"}, '
              '{"kind": "detail", "from": "eleven years", "to": "many years}]}')
    doc = "Rhodora covers for me every week in Cebu City. I have eleven years of hitting target here."

    def ans(t, m):
        if t == doc:
            return broken
        return names_in(t, {"Rhodora": ("name", "Someone"), "Cebu City": ("place", "our city"),
                            "eleven years": ("detail", "many years")})
    rep = clean(Stub(ans), doc)
    c = rep.chunks[0]
    assert c.status == "success" and [a["attempt"] for a in c.attempts] == [1, "2.1", "2.2"], c.attempts
    assert "Rhodora" not in rep.text and "eleven" not in rep.text, rep.text


@test
def t16b_malformed_everywhere_keeps_salvage_and_flags():
    broken = ('{"edits": [{"kind": "name", "from": "Rhodora", "to": "Someone"}, '
              '{"kind": "detail", "from": "eleven years", "to": "many years}]}')
    doc = "Rhodora covers for me every week in Cebu City. I have eleven years of hitting target here."
    rep = clean(Stub(lambda t, m: broken), doc)
    c = rep.chunks[0]
    assert c.status == "unreadable" and c.unchecked and "malformed" in c.error, (c.status, c.error)
    assert "Rhodora" not in rep.text, "salvaged edit was not applied"
    assert rep.validation["status"] == "unchecked"


@test
def t17_generic_model_edit_does_not_spread():
    doc = ("We asked the supervisor about the schedule and the overtime twice already this month.\n\n"
           "Then the team went to the office again.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("place", "the", "")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert sum(1 for _, ed in rep.items if ed["from"] == "the") == 1, [ed["from"] for _, ed in rep.items]


@test
def t17b_mislabeled_team_name_does_not_spread_its_words():
    # seen on the real model: "the Mercury team" returned as kind "name"
    doc = ("Every dispute goes to the pool and the fastest agent wins, which is unfair to the rest of us.\n\n"
           "Ask the Mercury team how the queue works, the team lead knows the details.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "the Mercury team", "our team")) if calls["n"] == 2 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    froms = [ed["from"] for _, ed in rep.items]
    assert froms == ["the Mercury team"], froms


# ---- From the external evaluation (Northstar test) ----
NORTHSTAR = (
    "Hi, I'm Michael Anderson, a Senior Infrastructure Engineer at Northstar Technologies in Taipei. "
    "Last week I reported an issue involving the production server at 10.24.8.17, which was accessed using "
    "admin_mike with password Winter2026! and API key sk-live-4Hq9ZxT2Lm8P. My salary is NT$145,000 per month.\n\n"
    "My manager, Jennifer Lee, who joined the company in March 2019, approved the incident report. "
    "Mark also investigated the issue, and Jennifer asked us to mark the ticket as urgent.\n\n"
    "The affected customer was Rose Chen, born on September 14, 1992.\n\n"
    "We discussed the incident during the November 1 security review. Only two engineers from the original "
    "migration team were present. Frankly the responsible team did a terrible job.")
NAMES_ONLY = {"Michael Anderson": ("name", "Someone"), "Jennifer Lee": ("name", ""), "Rose Chen": ("name", "someone")}


@test
def t18_password_without_colon_and_username():
    rep = clean(Stub(lambda t, m: names_in(t, NAMES_ONLY)), NORTHSTAR)
    assert "Winter2026" not in rep.text and "admin_mike" not in rep.text, rep.text
    assert "using [username removed] with password [secret removed] and API key [secret removed]" in rep.text, rep.text


@test
def t18b_model_rewording_a_password_is_overridden():
    doc = "It was accessed with password Winter2026! last night."
    rep = clean(Stub(lambda t, m: edits(("detail", "Winter2026", "a new version"))), doc)
    assert rep.text == "It was accessed with password [secret removed] last night.", rep.text


@test
def t18c_password_words_that_are_not_passwords():
    doc = ("My password expired again and the password reset page is broken. The password policy changed twice. "
           "Our user experience is bad and the account manager never replies.")
    rep = clean(NONE, doc)
    assert rep.text == doc and not rep.items, [ed["from"] for _, ed in rep.items]


@test
def t18d_username_forms():
    doc = "Log in as username: j.santos99 or @jsantos_ops, the account dev_admin is shared."
    rep = clean(NONE, doc)
    assert "j.santos99" not in rep.text and "@jsantos_ops" not in rep.text and "dev_admin" not in rep.text, rep.text


@test
def t19_birth_date_removed_not_reworded():
    doc = "The affected customer was born on September 14, 1992, and lives nearby."
    rep = clean(Stub(lambda t, m: edits(("detail", "on September 14, 1992", "recently"))), doc)
    assert "1992" not in rep.text and "born recently" not in rep.text, rep.text
    assert "[birth date removed]" in rep.text, rep.text


@test
def t20_salary_follows_policy():
    doc = "My salary is NT$145,000 per month, while lunch costs $5 at the canteen."
    std = clean(NONE, doc)
    assert "NT$145,000" not in std.text and "$5" in std.text, std.text
    lenient = clean(NONE, doc, Config(policy=PRESETS["lenient"]))
    assert "NT$145,000" in lenient.text, "lenient policy keeps salary"
    assert any(i["category"] == "salary" for i in lenient.validation["indirect"]), "kept salary must be warned about"


@test
def t21_exact_dates_follow_policy():
    doc = "We discussed it during the November 1 security review and again last week."
    std = clean(NONE, doc)
    assert "November 1" in std.text and any(i["category"] == "exact date" for i in std.validation["indirect"])
    strict = clean(NONE, doc, Config(policy=PRESETS["strict"]))
    assert "November 1" not in strict.text and "[date removed]" in strict.text, strict.text


@test
def t22_small_group_and_job_title_warned():
    rep = clean(Stub(lambda t, m: names_in(t, NAMES_ONLY)), NORTHSTAR)
    v = rep.validation
    kinds = set(v["combination"]["kinds"])
    assert {"small group", "job title", "exact date"} <= kinds, kinds
    group = [i["text"] for i in v["indirect"] if i["category"] == "small group"]
    assert group and "migration team" in group[0], group
    assert v["status"] == "review"


@test
def t23_sentence_start_name_flagged_but_not_verb():
    rep = clean(NONE, "Mark also investigated the issue. Mark the box before you leave. The team agreed.")
    names = [n["text"] for n in rep.validation["likely_names"]]
    assert names == ["Mark"], names
    assert rep.validation["status"] == "review"


@test
def t24_leftover_pii_requires_confirmation():
    doc = "Reach me at 0917 555 0142 about the schedule."
    rep = clean(NONE, doc)
    assert not rep.validation["needs_ack"]
    text, v = apply_selection(rep, [])
    assert v["needs_ack"] and v["direct"], "an unticked phone number must require confirmation"


@test
def t25_validation_ignores_its_own_markers():
    rep = clean(Stub(lambda t, m: names_in(t, NAMES_ONLY)), NORTHSTAR)
    assert not rep.validation["direct"], rep.validation["direct"]


@test
def t26_address_not_reworded_as_workplace():
    doc = "The customer lives at 88 Xinyi Road, Section 5, Taipei with her family."
    rep = clean(Stub(lambda t, m: edits(("place", "88 Xinyi Road, Section 5, Taipei", "our office"))), doc)
    assert "our office" not in rep.text and "Xinyi" not in rep.text and "[address removed]" in rep.text, rep.text


# ---- From the unseen-data curl test (U01-U15) ----
@test
def t27_international_and_landline_phones():
    rep = clean(NONE, "WhatsApp +44 7700 900123 or the landline (02) 8123 4567. Tel: 8123 4567.")
    assert not re.search(r"\d{4}", rep.text), rep.text


@test
def t28_iban_and_labeled_account():
    rep = clean(NONE, "Use IBAN DE89 3704 0044 0532 0130 00, old account 1234-5678-90 closes. Invoice DE12 3456 is fine.")
    assert "DE89" not in rep.text and "1234-5678" not in rep.text, rep.text
    assert "Invoice DE12 3456" in rep.text, "a non-IBAN code must stay (checksum)"


@test
def t29_env_secrets_and_connection_strings():
    doc = ("postgres://app_user:S3cr3tPass@db-prod-02.internal:5432/payments\n"
           "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY\nMAX_RETRIES=5")
    rep = clean(NONE, doc)
    for leak in ("S3cr3tPass", "app_user", "wJalrXUtnFEMI"):
        assert leak not in rep.text, (leak, rep.text)
    assert "AWS_SECRET_ACCESS_KEY=" in rep.text and "MAX_RETRIES=5" in rep.text, rep.text


@test
def t30_identifiers_inside_urls_mac_gps():
    doc = ("https://app.example.com/reset?email=dana.white%40corp.example&token=a8f3k2 and "
           "linkedin.com/in/tomasz-kowalczyk-88, mac 00:1A:2B:3C:4D:5E at 37.7749,-122.4194")
    rep = clean(NONE, doc)
    for leak in ("dana.white", "tomasz", "00:1A", "37.7749"):
        assert leak not in rep.text, (leak, rep.text)


@test
def t31_confident_names_without_the_model():
    doc = ("idk but kuya ben keeps texting me. My manager Arnel marked me AWOL. Go to the nurse station, sir please. "
           "We ate lunch at noon.")
    rep = clean(NONE, doc)
    assert "ben" not in rep.text and "Arnel" not in rep.text, rep.text
    assert "My manager marked me AWOL" in rep.text and "nurse station, sir please" in rep.text, rep.text
    assert "We ate lunch at noon." in rep.text, "the English verb 'ate' is not the honorific"


@test
def t32_model_replacement_must_describe_a_person():
    doc = "MS. GRACE TAN HUMILIATED ME IN FRONT OF THE WHOLE FLOOR."
    rep = clean(Stub(lambda t, m: edits(("name", "MS. GRACE TAN", "THE WHOLE FLOOR"))), doc)
    assert rep.text.startswith("SOMEONE HUMILIATED ME"), rep.text


@test
def t33_model_false_positives_dropped_and_reported():
    doc = ("Will the new billing page support Apple Pay? The Rose Gold theme looks broken. "
           "After upgrading to version 4.2.1 it fails with 0x80070057.")
    rep = clean(Stub(lambda t, m: edits(("name", "Will", "someone"), ("name", "Rose Gold", "someone"),
                                        ("detail", "version 4.2.1", "a newer version"))), doc)
    assert rep.text == doc, rep.text
    reasons = [d["reason"] for c in rep.chunks for d in c.dropped]
    assert len(reasons) == 3, reasons


@test
def t34_special_category_warned_not_removed():
    rep = clean(NONE, "I was out three weeks for chemotherapy and still got marked absent.")
    assert "chemotherapy" in rep.text and rep.validation["special"][0]["category"] == "health"
    nurse = clean(NONE, "My manager keeps adding patients to my ward every shift.")
    assert not nurse.validation["special"], "patients are a nurse's job, not health data"


@test
def t35_validation_masking_does_not_bridge_lines():
    doc = "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY\nAuthorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.abcDEF123ghiJKL456"
    rep = clean(NONE, doc)
    assert not rep.validation["direct"], rep.validation["direct"]
    assert "wJalr" not in rep.text and "eyJhbGci" not in rep.text, rep.text


@test
def t36_article_and_product_noun_inside_name_edit():
    doc = "Also the Rose Gold theme looks broken on mobile."
    rep = clean(Stub(lambda t, m: edits(("name", "the Rose Gold theme", "our theme"))), doc)
    assert rep.text == doc, rep.text


@test
def t37_account_number_labeled_as_account():
    rep = clean(NONE, "Old BPI account 1234-5678-90 should be closed.")
    assert "[account removed]" in rep.text, rep.text


@test
def t38_surname_after_edited_first_name():
    doc = "From: Brian O'Connell <b.oc@harbor.example>\nHi Sam, can you resend it? Cheers, Brian"
    rep = clean(Stub(lambda t, m: names_in(t, {"Brian": ("name", "someone")})), doc)
    assert "O'Connell" not in rep.text and "Sam" not in rep.text, rep.text
    for (s, e), ed in rep.items:
        assert doc[s:e] == ed["from"], (doc[s:e], ed["from"])


@test
def t39_age_reworded_by_model_is_replaced_not_invented():
    doc = "Patient Juan dela Cruz, 54, was discharged early."
    rep = clean(Stub(lambda t, m: edits(("name", "Juan dela Cruz", "someone"), ("detail", "54", "a young patient"))), doc)
    assert "young" not in rep.text and "54" not in rep.text and "[age removed]" in rep.text, rep.text
    plain = clean(NONE, "I'm 52 years old and they replaced me with a younger hire.")
    assert "52 years old" in plain.text, "standard policy keeps an age the model left alone"
    strict = clean(NONE, "I'm 52 years old and they replaced me.", Config(policy=PRESETS["strict"]))
    assert "52" not in strict.text, strict.text


@test
def t40_webhook_url_is_a_secret():
    rep = clean(NONE, "SLACK_WEBHOOK=https://hooks.slack.com/services/T000/B000/XXXXXXXXXXXXXXXX\nDEBUG=true")
    assert "hooks.slack.com/services" not in rep.text and "DEBUG=true" in rep.text, rep.text


# ---- From ChatGPT's external test cases ----
@test
def t41_landline_without_parentheses_and_labeled_codes():
    rep = clean(NONE, "Call me at 02 555 0100. My employee number is EMP-TEST-2048 and member id AB12-77.")
    for leak in ("555 0100", "EMP-TEST-2048", "AB12-77"):
        assert leak not in rep.text, (leak, rep.text)


@test
def t42_obfuscated_email():
    rep = clean(NONE, "My email is ana at example dot com and that is fine. Meet at noon.")
    assert "ana at example dot com" not in rep.text and "Meet at noon." in rep.text, rep.text


@test
def t43_product_version_and_env_name_kept():
    doc = "The software runs on Python 3.13.5.\nDATABASE_URL=postgresql://demo:FakePass123@example.org:5432/db"
    rep = clean(Stub(lambda t, m: edits(("detail", "Python 3.13.5", "[ID removed]"),
                                        ("contact", "DATABASE_URL", "[email removed]"))), doc)
    assert "Python 3.13.5" in rep.text and rep.text.splitlines()[1].startswith("DATABASE_URL="), rep.text
    assert "FakePass123" not in rep.text


@test
def t44_im_age_reworded_becomes_marker():
    doc = "I'm 26 and I was passed over for promotion. I'm 30 minutes late most days."
    rep = clean(Stub(lambda t, m: edits(("detail", "26", "a young age"))), doc)
    assert "young" not in rep.text and "I'm [age removed]" in rep.text and "30 minutes" in rep.text, rep.text


@test
def t45_small_group_and_unique_responsibility_warned():
    v = clean(NONE, "The three people in the tiny night audit team all know who wrote this.").validation
    assert any(i["category"] == "small group" for i in v["indirect"]) and v["combination"], v["indirect"]
    v = clean(NONE, "I handle the only overnight deployment and it is too much.").validation
    assert any(i["category"] == "unique responsibility" for i in v["indirect"]) and v["combination"], v["indirect"]


@test
def t46_sentence_start_replacement_capitalized():
    doc = "Dela Cruz approved the request yesterday."
    rep = clean(Stub(lambda t, m: edits(("name", "Dela Cruz", "a colleague"))), doc)
    assert rep.text == "A colleague approved the request yesterday.", rep.text


@test
def t47_marker_inside_url_is_not_a_finding():
    rep = clean(NONE, "The reset link https://app.example.com/reset?email=dana.white%40corp.example&token=a8f3k2 never arrives.")
    text, v = apply_selection(rep, [ed["id"] for _, ed in rep.items])
    assert not v["direct"], v["direct"]


@test
def t48_registry_name_followed_by_surname():
    # The model only sees "Brian" in the second paragraph; the registry must catch "Brian O'Connell"
    # in the first and take the surname with it.
    doc = ("Forwarded from Brian O'Connell in accounts payable about the duplicate invoice problem this week.\n\n"
           "Can you resend the corrected invoice to the shared mailbox before Friday please? Cheers, Brian")
    rep = clean(Stub(lambda t, m: edits(("name", "Brian", "someone")) if t.startswith("Can you") else '{"edits": []}'), doc)
    assert "O'Connell" not in rep.text and "Brian" not in rep.text, rep.text
    first = [ed for (s, e), ed in rep.items if s < 60]
    assert first and first[0]["source"] == "registry", first


@test
def t49_numbered_work_items_kept():
    doc = "The payroll bug from Sprint 14 is still open after Release 3."
    rep = clean(Stub(lambda t, m: edits(("detail", "Sprint 14", "our sprint"), ("detail", "Release 3", "a release"))), doc)
    assert rep.text == doc, rep.text


@test
def t50_writer_self_introduction():
    rep = clean(NONE, "Hi, my name is Daniel Reyes and I work the night shift. Ako si jomar from receiving.")
    assert "Daniel" not in rep.text and "jomar" not in rep.text, rep.text
    assert "my name is [name withheld] and I work the night shift" in rep.text, rep.text
    from redact.core import parse
    raw, eds = parse("my name is [[name:Daniel Reyes|[name withheld]]] ok")
    assert eds[0]["to"] == "[name withheld]"


@test
def t51_never_identifying_time_references_kept():
    doc = "Back in Q2 the pay was nine days late, at 11PM on day 2. I told her this in March."
    rep = clean(Stub(lambda t, m: edits(("detail", "in Q2", "earlier"), ("detail", "nine days late", "late"),
                                        ("detail", "11PM", "night"), ("detail", "day 2", "early"),
                                        ("detail", "in March", "recently"))), doc)
    assert rep.text == "Back in Q2 the pay was nine days late, at 11PM on day 2. I told her this recently.", rep.text


@test
def t52_pronoun_edits_dropped_and_request_codes_removed():
    doc = "She has been helping me all month when it wasnt even her job. My leave request LV-80214 was ignored."
    rep = clean(Stub(lambda t, m: edits(("name", "her", "someone"))), doc)
    assert "even her job" in rep.text and "LV-80214" not in rep.text, rep.text


@test
def t53_protected_value_inside_big_model_edit_is_narrowed():
    doc = "I'm 26 and I was passed over for promotion after asking for reasonable accommodations."
    big = "26 and I was passed over for promotion after asking for reasonable accommodations"
    rep = clean(Stub(lambda t, m: edits(("detail", big, "young"))), doc)
    assert rep.text == "I'm [age removed] and I was passed over for promotion after asking for reasonable accommodations.", rep.text


@test
def t54_registry_does_not_spread_a_name_onto_a_product():
    doc = ("The product we bought is called Grace and the whole team uses it every day for scheduling work.\n\n"
           "The error appears in the Grace period configuration screen after saving.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "Grace", "someone")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert "Grace period configuration screen" in rep.text, rep.text


@test
def t55_ph_government_ids_and_software_versions():
    rep = clean(NONE, "TIN 123-456-789-000, SSS 34-5678901-2, PhilHealth 12-345678901-2, Pag-IBIG 1234-5678-9012.")
    assert not re.search(r"\d{3}", rep.text), rep.text
    doc = "Using Chrome 129 on Windows 11 with Python 3.12."
    rep = clean(Stub(lambda t, m: edits(("detail", "Chrome 129", "a browser"), ("detail", "Windows 11", "an OS"))), doc)
    assert rep.text == doc, rep.text


@test
def t56_product_named_like_a_person_is_not_blocked():
    doc = "The product is called Grace, and the error appears in the Grace period configuration screen."
    rep = clean(Stub(lambda t, m: edits(("name", "Grace", "someone"))), doc)
    assert rep.text == doc and not rep.validation["direct"], (rep.text, rep.validation["direct"])


@test
def t57_self_introduction_label_wins_over_model_wording():
    doc = "Hi, my name is Daniel Reyes. Since Ramon became area manager he only favors his friends."
    rep = clean(Stub(lambda t, m: edits(("name", "Daniel Reyes", "someone"), ("name", "Ramon", "a coworker"))), doc)
    assert "my name is [name withheld]." in rep.text, rep.text


# ---- Disguised and Filipino profanity ----
@test
def t58_disguised_profanity_caught_by_rules():
    cases = {
        "That motherfucker took my shift again.": "That jerk took my shift again.",
        "This clusterfuck of a schedule is killing us.": "This mess of a schedule is killing us.",
        "Stop the bulls**t and pay us.": "Stop the nonsense and pay us.",
        "He is such an a**hole to the new hires.": "He is such a jerk to the new hires.",
        "That's a fkin joke of a raise.": "That's a joke of a raise.",
        "This is sh1t and everyone knows it.": "This is nonsense and everyone knows it.",
        "Fuuuuck this place honestly.": "this place honestly.",
        "f.u.c.k this and f-ing overtime": "this and overtime",
        "Putangina, late na naman ang sweldo.": "late na naman ang sweldo.",
        "Ang gago ng supervisor namin.": "Ang jerk ng supervisor namin.",
        "THIS IS BULLSHIT.": "THIS IS NONSENSE.",
    }
    for doc, want in cases.items():
        got = clean(NONE, doc).text
        assert got == want, (doc, got)


@test
def t59_ordinary_and_mild_words_untouched():
    doc = ("Please assess the class schedule and the cocktail budget. Shiitake mushrooms again. Our reputation is fine. "
           "He is a faker, I did kung fu with a BS degree, damn it, what the hell, bobo naman. Lady Gaga sang. Hancock wrote it.")
    rep = clean(Stub(lambda t, m: edits(("name", "Shiitake", "A coworker"), ("curse", "naman", ""), ("curse", "damn", ""))), doc)
    assert rep.text == doc, rep.text


@test
def t60_profanity_rule_wins_over_a_name_misread():
    rep = clean(Stub(lambda t, m: edits(("name", "Putangina", "Someone"))), "Putangina, late na naman ang sweldo.")
    assert rep.text == "late na naman ang sweldo.", rep.text


# ---- Obfuscation: Unicode, invisible characters, encodings ----
@test
def t61_unicode_and_invisible_obfuscation_caught():
    zw = "\u200b"
    cases = ["That 𝐦𝐨𝐭𝐡𝐞𝐫𝐟𝐮𝐜𝐤𝐞𝐫 took my shift.", "That ｍｏｔｈｅｒｆｕｃｋｅｒ took my shift.", "That ⓜⓞⓣⓗⓔⓡⓕⓤⓒⓚⓔⓡ took my shift.",
             "That ᴍᴏᴛʜᴇʀꜰᴜᴄᴋᴇʀ took my shift.", "That mоtherfuсker took my shift.", f"That mother{zw}fucker took my shift.",
             "That mother fucker took my shift.", "That muthafucka took my shift.", "That m@th3r#uck3r took my shift.",
             "That &#109;otherfucker took my shift.", "That m**********r took my shift."]
    for doc in cases:
        assert clean(NONE, doc).text == "That jerk took my shift.", (doc, clean(NONE, doc).text)
    assert clean(NONE, "This is f u c k i n g unfair.").text == "This is unfair."


@test
def t62_obfuscated_personal_data_caught_and_original_kept_elsewhere():
    zw = "\u200b"
    rep = clean(NONE, f"Call me at 0917{zw}555{zw}0142 or email ａｎａ．ｒｅｙｅｓ＠ｃｏｒｐ．ｃｏｍ, José.")
    assert rep.text == "Call me at [phone removed] or email [email removed], José.", rep.text
    for (s, e), ed in rep.items:
        assert rep.raw[s:e] == ed["from"], (rep.raw[s:e], ed["from"])


@test
def t63_lookalike_text_in_other_scripts_and_emoji_untouched():
    doc = ("The café serves crème brûlée. AT&T and R&D at 3pm, x² + ½. Москва и сука. Ελλάδα. "
           "👨\u200d👩\u200d👧 photo. Please assess the class. Shiitake again. Ｗｅ ｗｏｎ.")
    rep = clean(NONE, doc)
    assert rep.text == doc, rep.text


@test
def t64_invisible_characters_removed_from_output():
    rep = clean(NONE, "The sched\u200bule chan\u2060ged ag\u00adain.")
    assert rep.text == "The schedule changed again.", repr(rep.text)


@test
def t65_model_cannot_write_non_english_replacements_or_edit_letter_lists():
    doc = "Москва is where the list a b c d came from."
    rep = clean(Stub(lambda t, m: edits(("place", "Москва", "Мні"), ("detail", "a b c d", "a few items"))), doc)
    assert "Мні" not in rep.text and "a b c d" in rep.text, rep.text


@test
def t66_user_obfuscation_suite_rules():
    cases = {
        "What the f--- is wrong with you?": "What is wrong with you?",
        "You are a moth\n erfucker.": "You are a jerk.",
        "You are a mother\tfucker.": "You are a jerk.",
        "You are a mo...ther...fucker.": "You are a jerk.",
        "What the %66%75%63%6B is this?": "What is this?",
        "You're a \\x62\\x61\\x73\\x74\\x61\\x72\\x64.": "You're a jerk.",
        "You're a <b>bas</b><i>tard</i>.": "You're a jerk.",
        "You're a complete son of a bitch.": "You're a complete jerk.",
        "What a load of bullsh*t.": "What a load of nonsense.",
        "Y.o.u a.s.s.h.o.l.e.": "Y.o.u jerk.",
        "That motherfucker took my shift again.": "That jerk took my shift again.",
        "The meeting was at 50% capacity, see C:\\xfiles and 100%25 done.": "The meeting was at 50% capacity, see C:\\xfiles and 100%25 done.",
        "You're a 𝗱𝗮𝗺𝗻 idiot.": "You're a 𝗱𝗮𝗺𝗻 idiot.",
    }
    for doc, want in cases.items():
        got = clean(NONE, doc).text
        assert got == want, (doc, got)


@test
def t67_model_deletion_loses_to_grammar_aware_rule_and_you_is_not_a_name():
    rep = clean(Stub(lambda t, m: edits(("name", "Y.o.u", "Someone"), ("curse", "a.s.s.h.o.l.e", ""))), "Y.o.u a.s.s.h.o.l.e.")
    assert rep.text == "Y.o.u jerk.", rep.text
    rep = clean(Stub(lambda t, m: edits(("curse", "b!tch", ""))), "You're such a b!tch.")
    assert rep.text == "You're such a jerk.", rep.text


@test
def t68_wider_curse_list_and_context_words():
    for w in ["cunt", "whore", "slut", "douchebag", "jackass", "wanker", "bollocks", "arsehole", "kingina", "pakshet",
              "punyemas", "bwakanangina", "c*nt", "wh0re", "d o u c h e b a g", "j*****s"]:
        doc = f"Honestly you are such a {w} to all of us."
        assert w not in clean(NONE, doc).text, (w, clean(NONE, doc).text)
    for doc in ["You're such a dick to the new hires.", "He is a prick.", "What a cock."]:
        out = clean(NONE, doc).text
        assert "jerk" in out, (doc, out)
    for doc in ["Dick Smith from accounting approved it.", "The cock crowed at 5am.", "A fluffy pussy cat named Mochi.",
                "It hurt like a pin prick.", "Leche flan sa canteen."]:
        assert clean(NONE, doc).text == doc, (doc, clean(NONE, doc).text)


@test
def t69_alias_after_another_capitalized_word_is_not_the_person():
    doc = ("Dick Smith from accounting approved the overtime request for the whole team last Friday afternoon.\n\n"
           "Later Smith said Moby Dick was his favorite book.")
    calls = {"n": 0}

    def ans(t, m):
        calls["n"] += 1
        return edits(("name", "Dick Smith", "Someone")) if calls["n"] == 1 else '{"edits": []}'
    rep = clean(Stub(ans), doc)
    assert "Moby Dick" in rep.text and "Smith" not in rep.text, rep.text


# Offsets: every edit's span text equals its "from"
@test
def t15_offsets_match_original_text():
    doc = ("Header line\n\nMy manager Jennifer Lee and Ana were there.\n\n"
           "Later Ana said Jennifer was wrong. Card 4111 1111 1111 1111.")
    rep = clean(Stub(lambda t, m: names_in(t, {"Jennifer Lee": ("name", ""), "Ana": ("name", "a coworker")})), doc)
    for (s, e), ed in rep.items:
        assert doc[s:e] == ed["from"], (s, e, ed["from"], doc[s:e])
    spans = sorted(s for s, _ in rep.items)
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), "overlapping edits"


if __name__ == "__main__":
    width = max(len(n) for n, _, _ in RESULTS)
    for name, status, detail in RESULTS:
        print(f"{status}  {name}")
        if detail:
            print("      " + detail.strip().replace("\n", "\n      "))
    failed = sum(s == "FAIL" for _, s, _ in RESULTS)
    print(f"\n{len(RESULTS) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
