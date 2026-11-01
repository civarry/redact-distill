"""The instructions every model gets (base Qwen, trained Qwen, Apple's model, Claude), and reply parsing."""

import json
import re

PROMPT = """You protect employees who write anonymous workplace feedback. List the smallest edits that stop the text from identifying anyone. Change nothing else: never fix typos, rephrase, soften or add words.

Edit kinds:
- name: any person's name or nickname. Delete it if a role is right next to it ("my manager John" -> delete "John"). Otherwise replace it with the role the text gives, or "a coworker", "someone", "they".
- place: a branch, site, city, building, floor, ward or room that narrows down who wrote it. Delete it or make it generic ("our branch"). Keep places everyone shares (the break room, the office).
- detail: a fact that points to one person: tenure, age, exact dates, a role only one person has, a project or team name, a ticket number. Make it vaguer ("after my 11 years here" -> "after many years here"). If the detail is the complaint itself, keep it and only drop what narrows it down.
- curse: strong profanity (fuck, shit, bitch, asshole, bullshit, wtf and censored forms). Delete it. Only if deleting breaks the sentence, replace it with one of: nonsense, messed up, bad, angry, terrible, really, very. Keep mild words (damn, crap, sucks, idiot).
- contact: emails, phone numbers, employee IDs. Replace with "[email removed]", "[phone removed]" or "[ID removed]".

Do not edit: words that only look like names (mark, will, grace period), public figures, brands and software, the company's name, job titles alone.

Reply with JSON only: {"edits": [{"kind": "name", "from": "exact text", "to": "replacement"}]}. List edits in reading order, one per occurrence; "from" must be copied exactly from the text. If nothing needs editing, reply {"edits": []}."""


def reply(edits):
    """The exact answer a model is trained to give."""
    return json.dumps({"edits": [{"kind": e["kind"], "from": e["from"], "to": e["to"]} for e in edits]},
                      ensure_ascii=False)


def parse_reply(text):
    """Model text -> list of edits, or None if it isn't readable JSON in the expected shape."""
    if not text:
        return None
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    edits = obj.get("edits") if isinstance(obj, dict) else None
    if not isinstance(edits, list):
        return None
    out = []
    for e in edits:
        if isinstance(e, dict) and isinstance(e.get("from"), str) and e["from"].strip():
            out.append({"kind": str(e.get("kind", "")), "from": e["from"], "to": str(e.get("to") or "")})
    return out


def read_reply(text):
    """Model text -> (edits, state, error).

    state is "ok" (complete JSON in the expected shape), "cut" (the JSON stops partway, as when
    the token limit is hit), or "unreadable" (malformed JSON, or none). For "cut" and
    "unreadable", the complete edit objects before the break are returned, since they still
    protect someone; the caller must still treat the text as not fully checked."""
    edits = parse_reply(text)
    if edits is not None:
        return edits, "ok", None
    body = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    start = body.find('"edits"')
    salvaged = []
    if start != -1:
        for m in re.finditer(r"\{[^{}]*\}", body[start:]):
            try:
                e = json.loads(m.group(0))
            except json.JSONDecodeError:
                break                        # stop at the first broken object: later ones are unreliable
            if isinstance(e, dict) and isinstance(e.get("from"), str) and e["from"].strip():
                salvaged.append({"kind": str(e.get("kind", "")), "from": e["from"], "to": str(e.get("to") or "")})
    if start != -1 and not body.rstrip().endswith("}"):
        return salvaged, "cut", f"reply ends mid-JSON after {len(salvaged)} complete edits"
    return salvaged, "unreadable", (f"malformed JSON after {len(salvaged)} complete edits: " if salvaged
                                    else "no readable edit list in reply: ") + repr(body[:80])
