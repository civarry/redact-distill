"""Markup, edits and the checks that keep them honest.

An edit is {"kind", "from", "to"}: replace the next occurrence of `from` (after the previous
edit) with `to`. Edits are listed in reading order, one per occurrence. Applying them is
mechanical, so text outside the edited spans can't change: the model never gets to rewrite.
"""

import re

KINDS = ("name", "place", "detail", "curse", "contact")
CURSE_SWAPS = {"", "nonsense", "messed up", "bad", "angry", "terrible", "really", "very"}
CONTACT_SWAPS = {"[email removed]", "[phone removed]", "[ID removed]"}
# Only the rule net produces these; the model is never trained to.
RULE_SWAPS = {"[card removed]", "[secret removed]", "[IP removed]", "[address removed]"}
MAX_TO_WORDS = {"name": 4, "place": 4, "detail": 8, "curse": 2, "contact": 2}

CALENDAR = set("""January February March April May June July August September October November December
Monday Tuesday Wednesday Thursday Friday Saturday Sunday""".split())

MARK = re.compile(r"\[\[(\w+):([^\[\]|]+)\|((?:\[(?:email|phone|ID) removed\]|[^\[\]|])*)\]\]")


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


# Profanity net: only forms with one safe replacement that keeps the sentence readable. Others
# ("asshole", "bitch") depend on grammar, so they stay with the model.
CURSE_PATTERNS = [
    (re.compile(r"\bthe fuck\b", re.I), ""),
    (re.compile(r"\bfucked up\b", re.I), "messed up"),
    (re.compile(r"\bbullshit\b", re.I), "nonsense"),
    (re.compile(r"\b(?:fucking|effing|f\*+(?:ing|in)?)\b", re.I), ""),
    (re.compile(r"\bshitty\b", re.I), "bad"),
    (re.compile(r"\bpissed(?: off)?\b", re.I), "angry"),
    (re.compile(r"\b(?:wtf|stfu)\b", re.I), ""),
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
    return hits


def _luhn(digits):
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d) * (2 if alt else 1)
        total += n - 9 if n > 9 else n
        alt = not alt
    return total % 10 == 0


STREET = r"(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|Terrace|Way|Court|Ct|Place|Pl)\.?"
SECRET_PATTERNS = [
    # "password: X", "API key: X", "token = X": the value after the label
    re.compile(r"(?i)\b(?:password|passwd|pwd|api[ _-]?key|secret|token)\s*[:=]\s*(\S+?)(?=[,;.]?(?:\s|$))"),
    re.compile(r"\b(sk-[A-Za-z0-9-]{8,}|ghp_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|xox[bp]-[A-Za-z0-9-]{10,})\b"),
]


def regex_rigid(raw):
    """Formats rules recognize better than a model: cards, secrets, IPs, street addresses."""
    hits = []
    for m in re.finditer(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])", raw):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[card removed]"}))
    for pat in SECRET_PATTERNS:
        for m in pat.finditer(raw):
            hits.append((m.start(1), m.end(1), {"kind": "contact", "from": m.group(1), "to": "[secret removed]"}))
    for m in re.finditer(r"(?<!\d)(?<!\d\.)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d|\.\d)", raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[IP removed]"}))
    addr = re.compile(r"\b\d{1,6}\s+(?:[A-Z][a-z]+\s+){1,3}" + STREET +
                      r"(?:,?\s+(?:Apt|Unit|Suite|Ste)\.?\s*#?\w+)?(?:,\s*[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)?"
                      r"(?:,\s*[A-Z]{2}\s+\d{5})?")
    for m in addr.finditer(raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[address removed]"}))
    return hits


def merge_rules(raw, edits):
    """Add rule-found contacts, profanity and rigid formats the model missed, in reading order.

    A rule hit replaces model edits that sit entirely inside it (the model removing only part of
    a card number or an address); a rule hit that only partly overlaps a model edit is skipped,
    since the model's edit is the wider one."""
    try:
        spans = locate(raw, edits)
    except EditError:
        return edits
    return [ed for _, ed in merge_rules_at(raw, list(zip(spans, edits)))]


def merge_rules_at(raw, items):
    """merge_rules for ((start, end), edit) pairs whose positions are already known."""
    items = list(items)
    rules = sorted(regex_rigid(raw) + regex_contacts(raw) + regex_curses(raw), key=lambda h: (h[0], -h[1]))
    for s, e, ed in rules:
        inside = [it for it in items if s <= it[0][0] and it[0][1] <= e]
        clash = [it for it in items if it[0][0] < e and s < it[0][1] and it not in inside]
        if clash:
            continue
        items = [it for it in items if it not in inside] + [((s, e), ed)]
    items.sort(key=lambda x: x[0][0])
    return items
