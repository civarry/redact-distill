"""Markup, edits and the checks that keep them honest.

An edit is {"kind", "from", "to"}: replace the next occurrence of `from` (after the previous
edit) with `to`. Edits are listed in reading order, one per occurrence. Applying them is
mechanical, so text outside the edited spans can't change: the model never gets to rewrite.
"""

import re

KINDS = ("name", "place", "detail", "curse", "contact")
CURSE_SWAPS = {"", "nonsense", "messed up", "bad", "angry", "terrible", "really", "very", "jerk", "jerks",
               "a jerk", "mess"}
CONTACT_SWAPS = {"[email removed]", "[phone removed]", "[ID removed]"}
# Only the rule net produces these; the model is never trained to.
RULE_SWAPS = {"[card removed]", "[secret removed]", "[IP removed]", "[address removed]", "[username removed]",
              "[birth date removed]", "[salary removed]", "[date removed]", "[account removed]",
              "[device removed]", "[location removed]", "[age removed]"}
# The model's own wording tends to change the meaning of these ("born recently", "password a new
# version", a customer's home address as "our office"), so the rule's marker replaces any model
# edit around them.
RULE_PRIORITY = {"[secret removed]", "[username removed]", "[birth date removed]", "[address removed]",
                 "[salary removed]", "[account removed]", "[age removed]", "[name withheld]"}
MAX_TO_WORDS = {"name": 4, "place": 4, "detail": 8, "curse": 2, "contact": 2}

CALENDAR = set("""January February March April May June July August September October November December
Monday Tuesday Wednesday Thursday Friday Saturday Sunday""".split())

MARK = re.compile(r"\[\[(\w+):([^\[\]|]+)\|((?:\[(?:email|phone|ID) removed\]|\[name withheld\]|[^\[\]|])*)\]\]")


class EditError(ValueError):
    pass


def parse(marked):
    """Labeled text -> (raw, edits). Raises EditError on malformed markup."""
    raw, edits, pos = [], [], 0
    for m in MARK.finditer(marked):
        raw.append(marked[pos:m.start()])
        kind, orig, to = m.group(1), m.group(2), m.group(3)
        if kind not in KINDS:
            raise EditError(f"unknown kind {kind!r}")
        raw.append(orig)
        edits.append({"kind": kind, "from": orig, "to": to})
        pos = m.end()
    raw.append(marked[pos:])
    raw = "".join(raw)
    if "[[" in raw or "]]" in raw:
        raise EditError("leftover [[ or ]]: a mark is malformed")
    return raw, edits


def _find(text, needle, start):
    """Next occurrence of needle at or after start, on word boundaries."""
    left = r"(?<![\w])" if needle[:1].isalnum() else ""
    right = r"(?![\w])" if needle[-1:].isalnum() else ""
    m = re.compile(left + re.escape(needle) + right).search(text, start)
    return (m.start(), m.end()) if m else None


def locate(raw, edits):
    """Where each edit lands in raw, as (start, end). Raises EditError if one can't be found."""
    spans, cursor = [], 0
    for e in edits:
        hit = _find(raw, e["from"], cursor)
        if not hit:
            raise EditError(f"{e['from']!r} not found after position {cursor}")
        spans.append(hit)
        cursor = hit[1]
    return spans


def usable(raw, edits):
    """Keep the edits that can actually be applied in order: what a shipped tool would do with
    a model's answer. Edits that can't be found, or break the rules, are dropped."""
    kept, cursor = [], 0
    for e in edits:
        if rule_problems(e):
            continue
        hit = _find(raw, e["from"], cursor)
        if hit:
            kept.append(e)
            cursor = hit[1]
    return kept


def apply(raw, edits):
    """Apply edits to raw. A deletion also removes one neighbouring space, so no gap is left."""
    return apply_at(raw, list(zip(locate(raw, edits), edits)))


def apply_at(raw, items):
    """Apply ((start, end), edit) pairs, in reading order."""
    spans = [s for s, _ in items]
    edits = [e for _, e in items]
    out, pos = [], 0
    for (s, e), ed in zip(spans, edits):
        to = ed["to"]
        if not to:
            before = raw[s - 1] if s > 0 else ""
            after = raw[e] if e < len(raw) else ""
            if before == " " and raw[s - 2:s - 1] == "," and (after == "," or after in ".!?" and after):
                s -= 2                      # "my manager, Jennifer Lee, who" -> "my manager, who"
                                            # "another employee, Kevin Wu." -> "another employee."
            elif before == " " and (after in " ,.!?;:)" or after == ""):
                s -= 1                      # "the Cebu team" -> "the team"
            elif s == 0 and after == " ":
                e += 1                      # "WTF is this" -> "is this"
        out.append(raw[pos:s])
        out.append(to)
        pos = e
    out.append(raw[pos:])
    return "".join(out)


def rule_problems(e):
    """Reasons one edit breaks the rules, ignoring where it is."""
    kind, frm, to = e.get("kind"), e.get("from", ""), e.get("to", "")
    if kind not in KINDS:
        return [f"unknown kind {kind!r}"]
    found = []
    if kind == "curse" and to.lower() not in CURSE_SWAPS:   # NONSENSE in an all-caps rant is fine
        found.append(f"curse swap {to!r} not allowed")
    if kind == "contact" and to not in CONTACT_SWAPS | RULE_SWAPS:
        found.append(f"contact swap {to!r} not allowed")
    if len(to.split()) > MAX_TO_WORDS[kind]:
        found.append(f"{kind} replacement too long: {to!r}")
    # A replacement mustn't smuggle the original back in, or add new proper nouns.
    if to == frm:
        found.append("replacement is the same as the original")
    words = re.findall(r"[A-Z][a-z]+", frm)
    if kind == "detail" and words and frm.startswith(words[0]):
        words = words[1:]                   # "After 7 years here" -> "After many years here" is fine
    words = [w for w in words if w not in CALENDAR]  # "since September 3" -> "since September" is fine
    for word in words:
        if re.search(rf"\b{word}\b", to):
            found.append(f"replacement {to!r} still contains {word!r}")
    # Capitalized words look like new names; acronyms (CEO, HR) and ALL CAPS writing are fine.
    if kind == "name" and any(re.fullmatch(r"[A-Z][a-z]+\W*", w) for w in to.split()[1:]):
        found.append(f"name replacement {to!r} adds a capitalized word")
    return found


def problems(raw, edits):
    """Reasons an edit list breaks the rules. Empty means it's allowed (not that it's right)."""
    try:
        locate(raw, edits)
    except EditError as err:
        return [f"bad position: {err}"]
    return [p for e in edits for p in rule_problems(e)]


# Regex safety net for contact details: these are rigid, so rules beat a model here.
CONTACT_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email removed]"),
    (re.compile(r"(?<!\w)(?:\+?63[\s-]?|0)9\d{2}[\s-]?\d{3}[\s-]?\d{4}(?!\w)"), "[phone removed]"),
    (re.compile(r"(?<!\w)\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\w)"), "[phone removed]"),
    (re.compile(r"(?<!\w)(?:EMP|ID|EID|BADGE)[\s#:-]*\d{3,}(?!\w)", re.I), "[ID removed]"),
]


def regex_contacts(raw):
    """Contact edits found by rules, as (start, end, edit)."""
    hits = []
    for pat, to in CONTACT_PATTERNS:
        for m in pat.finditer(raw):
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": to}))
    hits.sort(key=lambda h: h[0])
    out, last = [], -1
    for s, e, ed in hits:
        if s >= last:
            out.append((s, e, ed))
            last = e
    return out


def merge_contacts(raw, edits):
    """Add regex contact edits the model missed, keeping reading order."""
    try:
        spans = locate(raw, edits)
    except EditError:
        return edits
    items = list(zip(spans, edits))
    for s, e, ed in regex_contacts(raw):
        if not any(s < b and a < e for (a, b), _ in items):
            items.append(((s, e), ed))
    items.sort(key=lambda x: x[0][0])
    return [ed for _, ed in items]


# Profanity net. Multi-word forms here; single words, including joined, masked, leetspeak and
# Filipino profanity, in redact/profanity.py.
CURSE_PATTERNS = [
    (re.compile(r"\bthe fuck\b", re.I), ""),
    (re.compile(r"\bfucked up\b", re.I), "messed up"),
    (re.compile(r"\bpissed(?: off)?\b", re.I), "angry"),
]


def regex_curses(raw):
    hits = []
    for pat, to in CURSE_PATTERNS:
        for m in pat.finditer(raw):
            word = m.group(0)
            if word.isupper() and to:
                to_cased = to.upper()          # keep ALL CAPS rants in caps
            else:
                to_cased = to
            hits.append((m.start(), m.end(), {"kind": "curse", "from": word, "to": to_cased}))
    from .profanity import detect
    taken = [(a, b) for a, b, _ in hits]
    hits += [h for h in detect(raw) if not any(h[0] < b and a < h[1] for a, b in taken)]
    return hits


def _luhn(digits):
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d) * (2 if alt else 1)
        total += n - 9 if n > 9 else n
        alt = not alt
    return total % 10 == 0


STREET = r"(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|Terrace|Way|Court|Ct|Place|Pl)\.?"
def regex_rigid(raw):
    """Formats rules recognize better than a model: cards, IPs, street addresses. Credentials,
    usernames, birth dates and policy-driven values live in redact/sensitive.py."""
    hits = []
    for m in re.finditer(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])", raw):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[card removed]"}))
    for m in re.finditer(r"(?<!\d)(?<!\d\.)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d|\.\d)", raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[IP removed]"}))
    addr = re.compile(r"\b\d{1,6}\s+(?:[A-Z][a-z]+\s+){1,3}" + STREET +
                      r"(?:,?\s+(?:Apt|Unit|Suite|Ste)\.?\s*#?\w+)?(?:,\s*[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)?"
                      r"(?:,\s*[A-Z]{2}\s+\d{5})?")
    for m in addr.finditer(raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[address removed]"}))
    return hits


def merge_rules(raw, edits, policy=None):
    """Add rule-found contacts, profanity and rigid formats the model missed, in reading order.

    A rule hit replaces model edits that sit entirely inside it (the model removing only part of
    a card number or an address); a rule hit that only partly overlaps a model edit is skipped,
    since the model's edit is the wider one."""
    try:
        spans = locate(raw, edits)
    except EditError:
        return edits
    return [ed for _, ed in merge_rules_at(raw, list(zip(spans, edits)), policy)]


def rule_hits(raw, policy=None):
    """Every rule detection as (start, end, edit), overlapping hits merged into one span."""
    from .sensitive import detect
    hits = sorted(detect(raw, policy) + regex_rigid(raw) + regex_contacts(raw) + regex_curses(raw),
                  key=lambda h: (h[0], -h[1]))
    merged = []
    for s, e, ed in hits:
        if merged and s < merged[-1][1] and not ed.get("override_only") and not merged[-1][2].get("override_only"):
            ps, pe, ped = merged[-1]
            ne = max(pe, e)
            merged[-1] = (ps, ne, {**ped, "from": raw[ps:ne]})
        else:
            merged.append((s, e, {**ed, "source": "rule"}))
    return merged


def merge_rules_at(raw, items, policy=None):
    """Combine model edits with rule detections. Rules take precedence over the model:

    - a rule hit that touches no model edit is added as is;
    - a rule hit entirely inside a model edit is already removed by it, so the model's wording
      stays, unless the model's replacement repeats the sensitive value;
    - any other overlap (partial, or a model edit inside the rule hit) is merged into one span
      covering both, with the rule's replacement, so no part of the value is left showing.
    Returns ((start, end), edit) pairs, non-overlapping, in reading order."""
    items = [((s, e), {**ed, "source": ed.get("source", "model")}) for (s, e), ed in items]
    for s, e, ed in rule_hits(raw, policy):
        touching = [it for it in items if it[0][0] < e and s < it[0][1]]
        if ed.get("override_only"):
            if not touching:
                continue                    # policy keeps these unless the model already edited one
            ed = {k: v for k, v in ed.items() if k != "override_only"}
        if not touching:
            items.append(((s, e), ed))
            continue
        if ed["kind"] == "curse" and all(it[1].get("kind") in ("name", "curse") for it in touching) \
                and all(len(raw[a:b].split()) <= len(raw[s:e].split()) + 1 for (a, b), _ in touching):
            # The model read a curse as a name ("Putangina" -> "Someone"), or deleted it where the
            # rule knows a grammatical replacement ("such a b!tch" -> "such a jerk"): the rule wins.
            items = [it for it in items if it not in touching] + [((s, e), ed)]
            continue
        if len(touching) == 1:
            (ms, me), med = touching[0]
            inside = ms <= s and e <= me
            if inside and raw[s:e].lower() not in med["to"].lower() and ed["to"] not in RULE_PRIORITY:
                continue                    # already removed by the model's edit
            if inside and ed["to"] in RULE_PRIORITY and len(raw[ms:me].split()) > len(raw[s:e].split()) + 3:
                # A protected value inside a much larger model edit ("I'm 26 and I was passed over
                # for promotion..."): replace just the value, not everything the model grabbed.
                items = [it for it in items if it is not touching[0]] + [((s, e), {**ed, "narrowed": med["from"]})]
                continue
        ns = min([s] + [it[0][0] for it in touching])
        ne = max([e] + [it[0][1] for it in touching])
        union = {**ed, "from": raw[ns:ne], "source": "rule",
                 "absorbed": [it[1]["from"] for it in touching]}
        items = [it for it in items if it not in touching] + [((ns, ne), union)]
    items.sort(key=lambda x: x[0][0])
    return items
