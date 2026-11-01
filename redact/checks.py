"""Final validation and document-level privacy analysis, run on the cleaned text.

Nothing here edits text. It reports, in three separate categories:

- direct PII: values the deterministic detectors still find, and registered entities (names,
  places, details detected elsewhere in the document) still present;
- indirect identifiers: facts that are harmless alone but can identify someone together
  (a unique role, tenure, age, dates, a reporting line, a named office, education, past
  employer). A warning is raised for a uniqueness claim, or for two or more different kinds;
- organizational confidentiality: internal project names and infrastructure details. These
  are not personal data and are never redacted by these checks; they are listed for review.

Passing these checks does not mean the text is anonymous. They only catch what they look for.
"""

import re

from .core import rule_hits
from .entities import EVERYDAY, PRODUCT_WORDS
from .policy import Policy
from .sensitive import MONEY, PAY_WORDS

# The engine's markers ("[secret removed]") and gateway placeholders ("[PERSON]", "[EMAIL_002]").
MARKER = re.compile(r"\[[A-Za-z ]+ removed\]|\[[A-Z][A-Z_]*(?:_\d+)?\]")
COMMON_CAPS = set("""I I'm I've I'd I'll Monday Tuesday Wednesday Thursday Friday Saturday Sunday January
February March April May June July August September October November December HR IT OT PTO CEO COO CFO
CTO VP QA OK AM PM ID""".split())

INDIRECT = [
    ("unique role", re.compile(r"\b(?:the\s+)?(?:only|sole|first|last|single)\s+(?:[\w'-]+\s+){0,5}?"
                               r"(?:persons?|people|ones?|employees?|engineers?|wom[ae]n|m[ae]n|nurses?|agents?|analysts?|developers?|"
                               r"managers?|leads?|members?|hires?|workers?|staff|techs?|technicians?|teachers?|drivers?|"
                               r"guards?|cooks?|chefs?|accountants?|associates?|specialists?|designers?|cardiologists?|"
                               r"doctors?|officers?|operators?|females?|males?|filipinas?|filipinos?|interns?|admins?)\b", re.I)),
    ("small group", re.compile(r"\b(?:the\s+)?(?:two|three|four|five|2|3|4|5|few)\s+(?:people|of us|employees|members|"
                               r"staff)\s+(?:in|on|from)\s+(?:the\s+|our\s+)?(?:[\w'-]+\s+){0,4}?(?:team|group|unit|"
                               r"shift|crew|department|squad)\b", re.I)),
    ("unique responsibility", re.compile(r"\b(?:I(?:'m| am)?|handle|handles|run|runs|own|owns|do|does|manage|"
                                         r"manages|cover|covers)\s+the\s+only\s+(?:[\w'-]+\s+){0,3}?[\w'-]+\b", re.I)),
    ("small group", re.compile(r"\b(?:only|just)\s+(?:two|three|four|five|2|3|4|5|a\s+few|a\s+handful\s+of)\s+"
                               r"(?:[\w'-]+\s+){0,3}?"
                               r"(?:persons?|people|ones?|employees?|engineers?|wom[ae]n|m[ae]n|nurses?|agents?|analysts?|developers?|"
                               r"managers?|leads?|members?|hires?|workers?|staff|techs?|technicians?|teachers?|drivers?|"
                               r"guards?|cooks?|chefs?|accountants?|associates?|specialists?|designers?|cardiologists?|"
                               r"doctors?|officers?|operators?|females?|males?|filipinas?|filipinos?|interns?|admins?)\b"
                               r"(?:\s+(?:from|in|on|of)\s+(?:the\s+|our\s+)?(?:[\w'-]+\s+){0,3}?(?:team|group|"
                               r"department|squad|unit|shift|project|crew))?", re.I)),
    ("job title", re.compile(r"\b(?:Senior|Junior|Lead|Principal|Staff|Chief|Head|Deputy|Assistant|Associate|Regional)"
                             r"(?:\s+[A-Z][a-z]+){0,2}\s+(?:Engineer|Manager|Analyst|Director|Officer|Specialist|"
                             r"Architect|Developer|Designer|Consultant|Coordinator|Administrator|Supervisor|Nurse|"
                             r"Accountant|Scientist|Technician|Lead)\b")),
    ("tenure", re.compile(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                          r"fifteen|twenty)\s+(?:years?|months?)\s+(?:here|with|at|in|of service|on the job|now)\b"
                          r"|\bsince\s+(?:19|20)\d\d\b|\bjoined\b[^.]{0,40}\b(?:19|20)\d\d\b", re.I)),
    ("age", re.compile(r"\b\d{2}[- ]year[- ]old\b|\bI(?:'m| am)\s+\d{2}\b|\baged?\s+\d{2}\b", re.I)),
    ("exact date", re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|"
                              r"November|December)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+(?:19|20)\d\d)?\b"
                              r"|\b\d{1,2}/\d{1,2}/(?:19|20)?\d\d\b")),
    ("reporting line", re.compile(r"\breport(?:s|ing|ed)?\s+(?:directly\s+)?to\s+(?:the\s+|our\s+|my\s+)?"
                                  r"(?:[A-Z][\w-]*\s+){0,3}(?:VP|Director|Head|Chief|CEO|CTO|COO|CFO|Manager|"
                                  r"Lead|Supervisor)\b[\w\s]{0,30}", re.I)),
    ("named location", re.compile(r"\b(?:in|at|from)\s+(?:the\s+)?[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+"
                                  r"(?:office|branch|site|plant|warehouse|store|hub|campus|headquarters|HQ)\b")),
    ("education", re.compile(r"\b(?:graduated|degree|diploma|studied)\b[^.]{0,40}\b(?:from|at)\s+[A-Z]\w+", re.I)),
    ("past employer", re.compile(r"\b(?:previously|formerly|used to)\s+work(?:ed)?\s+(?:at|for)\s+[A-Z]\w+"
                                 r"|\bcame (?:over )?from\s+[A-Z]\w+", re.I)),
]
ORGANIZATIONAL = [
    ("project name", re.compile(r"\b(?:Project|Operation|Program)\s+[A-Z]\w+")),
    ("team name", re.compile(r"\bTeam\s+[A-Z]\w+")),
    ("infrastructure", re.compile(r"\b(?:staging|production|prod|dev)\s+(?:server|database|db|cluster)\b"
                                  r"|\b(?:server|host)\s+[a-z0-9-]+\.\w+", re.I)),
]


SPECIAL = [
    ("health", re.compile(r"(?i)\b(?:chemo(?:therapy)?|cancer|tumou?r|hiv|aids|pregnan(?:t|cy)|miscarriage|diagnos(?:is|ed)|"
                          r"depression|bipolar|adhd|autism|autistic|disabilit(?:y|ies)|surgery|rehab|mental health|"
                          r"medical leave|therapy|dialysis|diabetes|seizures?|epilep(?:sy|tic)|psychiatri\w*|"
                          r"discharged|admitted to|hospitali[sz]ed|confined)\b")),
    ("religion", re.compile(r"(?i)\b(?:muslim|islam|christian|catholic|hindu|jewish|buddhist|iglesia ni cristo|born again|"
                            r"hijab|mosque|church|ramadan|sabbath)\b")),
    ("sexual orientation or gender identity", re.compile(r"(?i)\b(?:gay|lesbian|bisexual|transgender|trans woman|"
                                                         r"trans man|lgbtq?\+?|non-binary|queer)\b")),
    ("union or political", re.compile(r"(?i)\b(?:union member(?:ship)?|labou?r union|political party)\b")),
    ("criminal record", re.compile(r"(?i)\b(?:criminal record|arrested|convicted|probation|parole)\b")),
]


def special_categories(clean):
    """Sensitive personal data (health, religion, orientation...). Often the point of a complaint,
    so never removed automatically, but always worth a second look."""
    out = []
    for name, pat in SPECIAL:
        for m in pat.finditer(clean):
            out.append({"category": name, "text": m.group(0), "start": m.start(), "end": m.end()})
    return out


def _found(text, pattern):
    left = r"(?<![\w])" if pattern[:1].isalnum() else ""
    right = r"(?![\w])" if pattern[-1:].isalnum() else ""
    return [m.span() for m in re.finditer(left + re.escape(pattern) + right, text)]


def direct_pii(clean, policy=None):
    """Values the deterministic detectors still find in the cleaned text."""
    out = []
    # Our own markers ("[secret removed]") must not look like new findings: mask them first,
    # keeping their length so positions still match the cleaned text.
    # Masked with quote characters: no value pattern accepts them, and unlike spaces they can't
    # let a label reach across the gap to the next line ("KEY=[secret removed]\nAuthorization:").
    masked = MARKER.sub(lambda m: '"' * len(m.group(0)), clean)
    markers = [m.span() for m in MARKER.finditer(clean)]
    for s, e, ed in rule_hits(masked, policy):
        if ed.get("override_only"):
            continue
        if any(a <= s and e <= b for a, b in markers):
            continue                    # the finding is our own marker, whatever pattern matched it
        category = "profanity" if ed["kind"] == "curse" else "direct PII"
        out.append({"category": category, "text": clean[s:e], "start": s, "end": e, "marker": ed["to"],
                    "message": f"still contains {ed['to'] or 'profanity'}-type value"})
    return out


def registry_residue(clean, registry):
    out = []
    for text, eid in registry.patterns():
        if len(text) < 3:
            continue
        for s, e in _found(clean, text):
            nxt = re.match(r"\s+([A-Za-z]+)", clean[e:])
            if nxt and nxt.group(1).lower() in PRODUCT_WORDS:
                continue                    # "Grace period": the registry skipped it on purpose
            out.append({"category": "direct PII", "text": text, "start": s, "end": e, "entity_id": eid,
                        "message": f"{eid} still appears"})
    uniq, seen = [], set()
    for w in out:
        k = (w["start"], w["end"])
        if k not in seen:
            seen.add(k)
            uniq.append(w)
    return uniq


def possible_names(clean, known_ok=()):
    """Capitalized words mid-sentence that no detector removed: maybe a missed name, maybe a brand."""
    found = {}
    clean = MARKER.sub(lambda m: " " * len(m.group(0)), clean)
    for m in re.finditer(r"\b[A-Z][a-z]{2,}\b", clean):
        w = m.group(0)
        before = clean[:m.start()].rstrip()
        if not before or before[-1] in ".!?\n:\"'(•-*" or w in COMMON_CAPS or w in known_ok:
            continue
        found.setdefault(w, []).append(m.start())
    return [{"category": "possible name", "text": w, "count": len(p), "start": p[0]} for w, p in found.items()]


STARTERS = set("""The This That These Those There Then We I It They He She You Our My Your His Her Their But And
So Also Last Yesterday Today Tomorrow Now When While After Before During Every Each Some Most Many No Not Please
If As At In On For With From Since Because Although However Anyway Honestly Frankly Hi Hello Dear Thanks Thank
Management Everyone Nobody Someone Somebody One Two Three Who What Why How Where Which Even Still Just Only""".split())
LIKELY_NAME = re.compile(r"(?:^|(?<=[.!?\n]\s)|(?<=[.!?]\s\s))([A-Z][a-z]{2,})\s+(?:also\s+|then\s+|never\s+|always\s+|just\s+)?"
                         r"(?:said|says|told|tells|asked|asks|investigated|reported|called|emailed|shouted|yelled|"
                         r"approved|refused|wrote|sent|took|takes|keeps|kept|made|makes|left|came|went|knows|knew|"
                         r"thinks|thought|wants|wanted|gave|gives|got|gets|is|was|has|had|did|does|will|would|can|could)\b")


def likely_names(clean, known_ok=()):
    """Capitalized words opening a sentence and followed by a verb ("Mark also investigated"):
    the other possible-name check skips sentence starts, where every word is capitalized."""
    out = []
    for m in LIKELY_NAME.finditer(clean):
        w = m.group(1)
        if w in STARTERS or w in COMMON_CAPS or w in known_ok:
            continue
        out.append({"category": "likely name", "text": w, "start": m.start(1), "end": m.end(1),
                    "message": f"“{w}” opens a sentence like a person's name" +
                               (" (it is also an everyday word)" if w.lower() in EVERYDAY else "")})
    return out


def kept_salaries(clean):
    out = []
    for m in MONEY.finditer(clean):
        left = re.split(r"[.!?\n,;]", clean[max(0, m.start() - 60):m.start()])[-1]
        right = re.split(r"[.!?\n,;]", clean[m.end():m.end() + 60])[0]
        if PAY_WORDS.search(left) or PAY_WORDS.search(right):
            out.append({"category": "salary", "text": m.group(0), "start": m.start(), "end": m.end()})
    return out


def context_risks(clean, policy=None):
    indirect, org = [], []
    for name, pat in INDIRECT:
        for m in pat.finditer(clean):
            indirect.append({"category": name, "text": m.group(0).strip(), "start": m.start(), "end": m.end()})
    for name, pat in ORGANIZATIONAL:
        for m in pat.finditer(clean):
            org.append({"category": name, "text": m.group(0).strip(), "start": m.start(), "end": m.end()})
    policy = policy or Policy()
    if policy.salary == "warn":
        indirect += kept_salaries(clean)
    if policy.exact_dates == "remove":
        indirect = [i for i in indirect if i["category"] != "exact date"]
    kinds = sorted({i["category"] for i in indirect})
    combination = None
    if {"unique role", "small group", "unique responsibility"} & set(kinds) or len(kinds) >= 2:
        combination = {"kinds": kinds,
                       "message": ("These details together could point to one person: " + ", ".join(kinds))
                       if len(kinds) >= 2 else "Being one of only a few (or the only one) can identify people on its own."}
    return {"indirect": indirect, "organizational": org, "combination": combination}


def validate(clean, items, registry, chunk_results, large_words=12, policy=None):
    """Everything the writer should know before submitting. Never claims the text is anonymous."""
    unchecked = [{"chunk_id": c.chunk_id, "status": c.status, "error": c.error, "start": c.start, "end": c.end}
                 for c in chunk_results if c.unchecked]
    large = [{"edit_id": ed.get("id"), "from": ed["from"], "words": len(ed["from"].split())}
             for _, ed in items if len(ed["from"].split()) > large_words]
    replacement_words = {w for _, ed in items for w in re.findall(r"[A-Z][a-z]+", ed.get("to", ""))}
    policy = policy or Policy()
    direct = direct_pii(clean, policy) + registry_residue(clean, registry)
    ctx = context_risks(clean, policy)
    names = possible_names(clean, known_ok=replacement_words)
    likely = likely_names(clean, known_ok=replacement_words)
    special = special_categories(clean)
    if unchecked:
        status = "unchecked"
    elif direct or ctx["combination"] or large or likely:
        status = "review"
    else:
        status = "checks_passed"
    return {
        "status": status,
        "unchecked_chunks": unchecked,
        "direct": direct,
        "indirect": ctx["indirect"],
        "combination": ctx["combination"],
        "organizational": ctx["organizational"],
        "possible_names": names,
        "likely_names": likely,
        "special": special,
        "policy": policy.name,
        "needs_ack": bool(unchecked or direct),
        "large_edits": large,
        "note": "Checks passing does not guarantee anonymity: they only catch what they look for.",
    }
