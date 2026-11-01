"""Document-level entity registry: keeps redaction consistent across chunks.

The model works one chunk at a time, so it can catch "Jennifer Lee" in one paragraph and miss
"Jennifer" in another. The registry collects what was detected anywhere in the document and
finds the other occurrences, deterministically:

- exact repeats of a detected name, place or multi-word detail;
- parts of a detected multi-word name ("Jennifer", "Lee"), as capitalized standalone words.

Safeguards (identity is never guessed):
- a name part shared by two detected people ("Jennifer Lee", "Jennifer Cruz") is not linked to
  either; a bare "Jennifer" is still removed, as a separate entity marked ambiguous;
- a matched part followed by another capitalized name-like word ("Jennifer Santos") is treated
  as a different person: removed, marked unverified, not linked;
- a name part that is also an everyday word ("Mark", "Will", "Rose") is matched only
  mid-sentence, never at the start of a sentence, and matching is case-sensitive ("mark" never
  matches);
- roles ("my manager") are never associated with a name.
"""

import re
from dataclasses import asdict, dataclass, field

TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "dra", "engr", "atty", "prof", "sir", "maam", "ma'am",
          "madam", "coach", "chef", "sgt", "kuya", "ate", "tito", "tita", "director", "manager", "nurse",
          "agent", "dispatcher", "teacher", "officer", "captain", "partner"}
# Name parts that are also everyday words: matched only mid-sentence.
EVERYDAY = set("""mark will rose grace bill sue frank joy hope max jack may june april august faith dawn summer
amber ruby pearl art rich chase hunter page young king long white black brown green gray grey reed rock
stone bishop cash dean drew gene guy jean jordan lane lee park ray rod sky star sunny tom victor wade ward
winter amy""".split())
PRODUCT_WORDS = set("""theme banner notice page button plan package edition mode color colour collection sale promo
feature template app menu tab screen setting settings option period widget tier bundle gold""".split())
NAMEISH = re.compile(r"^(?:[A-Z][a-z'’-]+|[A-Z]{2,})$")
WORD = re.compile(r"[A-Za-z][A-Za-z'’.-]*")
PREFIX = {"name": "PERSON", "place": "PLACE", "detail": "DETAIL"}


@dataclass
class Occurrence:
    start: int
    end: int
    text: str
    chunk_id: str
    source: str          # "model", "rule" or "registry"
    match: str = "detected"   # "detected", "exact" or "alias"


@dataclass
class Entity:
    entity_id: str
    type: str
    canonical: str
    aliases: list = field(default_factory=list)
    occurrences: list = field(default_factory=list)
    chunk_ids: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    replacement: str = ""
    confidence: str = "detected"   # "detected", "ambiguous" or "unverified"
    note: str = ""

    def to_json(self):
        d = asdict(self)
        d["occurrences"] = [asdict(o) for o in self.occurrences]
        return d


SURNAME = re.compile(r"[ \t]+((?:O['’]|Mc|Mac)?[A-Z][a-z'’]+(?:-[A-Z][a-z'’]+)?|[A-Z]{2,})\b")


def core_tokens(text):
    """Name words without titles or trailing punctuation: "Ma'am Liza Cruz," -> ["Liza", "Cruz"]."""
    out = []
    for w in WORD.findall(text):
        w = w.strip(".'’-")
        if w and w.lower().replace("'", "").replace("’", "") not in {t.replace("'", "") for t in TITLES}:
            out.append(w)
    return out


def sentence_start(raw, pos):
    before = raw[:pos].rstrip(" \t\"'(")
    return not before or before[-1] in ".!?\n:-•*"


def match_case(raw, start, end, word):
    """Make a replacement fit where it goes: capitalized at a sentence start, ALL CAPS in caps text."""
    original = raw[start:end]
    if original.isupper() and len(original) > 1:
        return word.upper()
    if sentence_start(raw, start):
        return word[:1].upper() + word[1:]
    return word


def specific(ent):
    """Only specific entities are searched for elsewhere: a name needs a name-like word; a place
    or detail needs a capital letter or a digit (and details at least two words). A model edit on
    "the" or "team" must not spread across the document."""
    words = ent.canonical.split()
    if ent.type == "name":
        return any(NAMEISH.match(w.strip(".,'’")) and w.lower() not in TITLES for w in words)
    if ent.type == "detail" and len(words) < 2:
        return False
    return bool(re.search(r"[A-Z0-9]", ent.canonical)) and len(ent.canonical) >= 3


class Registry:
    def __init__(self):
        self.entities = []
        self._counts = {}

    def _new(self, kind, canonical, **kw):
        prefix = PREFIX[kind]
        self._counts[prefix] = self._counts.get(prefix, 0) + 1
        ent = Entity(f"{prefix}_{self._counts[prefix]:03d}", kind, canonical, **kw)
        self.entities.append(ent)
        return ent

    @staticmethod
    def _add(ent, occ):
        ent.occurrences.append(occ)
        if occ.chunk_id not in ent.chunk_ids:
            ent.chunk_ids.append(occ.chunk_id)
        if occ.source not in ent.sources:
            ent.sources.append(occ.source)

    @classmethod
    def build(cls, raw, items, chunk_of):
        """Group detected name, place and detail edits into entities. Tags each edit with its
        entity_id. items: ((start, end), edit) pairs; chunk_of(pos) -> chunk id."""
        reg = cls()
        by_key = {}
        singles = []
        for (s, e), ed in items:
            kind = ed.get("kind")
            if kind not in PREFIX:
                continue
            text = raw[s:e]
            key = (kind, " ".join(core_tokens(text)) if kind == "name" else text)
            if not key[1]:
                continue
            occ = Occurrence(s, e, text, chunk_of(s), ed.get("source", "model"))
            if key in by_key:
                ent = by_key[key]
            else:
                ent = reg._new(kind, key[1], replacement=ed.get("to", ""))
                by_key[key] = ent
                if kind == "name" and len(core_tokens(text)) == 1:
                    singles.append(ent)
            reg._add(ent, occ)
            ed["entity_id"] = ent.entity_id

        people = [x for x in reg.entities if x.type == "name" and len(x.canonical.split()) > 1]
        shared = {}
        for p in people:
            for tok in set(p.canonical.split()):
                shared.setdefault(tok, []).append(p)
        for p in people:
            # Only name-like parts can be aliases: "the Mercury team" mislabeled as a name must not
            # turn "the" and "team" into names.
            p.aliases = sorted(t for t in set(p.canonical.split())
                               if len(t) >= 3 and len(shared[t]) == 1 and NAMEISH.match(t)
                               and t.lower() not in TITLES)
        # A detected bare first name joins the one person it matches; if several match, it stays apart.
        for single in singles:
            owners = shared.get(single.canonical, [])
            if len(owners) == 1:
                owner = owners[0]
                for occ in single.occurrences:
                    reg._add(owner, occ)
                for (s, e), ed in items:
                    if ed.get("entity_id") == single.entity_id:
                        ed["entity_id"] = owner.entity_id
                reg.entities.remove(single)
            elif len(owners) > 1:
                single.confidence = "ambiguous"
                single.note = "first name shared by " + ", ".join(o.entity_id for o in owners) + "; not linked"
        return reg

    def propagate(self, raw, items, chunk_of):
        """Find undetected occurrences of registered entities. Returns new ((start, end), edit)
        items that don't overlap existing ones."""
        taken = [span for span, _ in items]
        new = []

        def free(s, e):
            return not any(s < b and a < e for a, b in taken)

        def add(s, e, ed, ent, match):
            taken.append((s, e))
            new.append(((s, e), ed))
            self._add(ent, Occurrence(s, e, raw[s:e], chunk_of(s), "registry", match))

        for ent in list(self.entities):
            if not specific(ent):
                continue                    # generic text ("the", "team") must never spread
            patterns = [(ent.canonical, "exact")] if ent.type != "name" else [(ent.canonical, "exact")]
            if ent.type == "name":
                patterns += [(a, "alias") for a in ent.aliases if a != ent.canonical]
            for pat, match in patterns:
                left = r"(?<![\w])" if pat[:1].isalnum() else ""
                right = r"(?![\w])" if pat[-1:].isalnum() else ""
                for m in re.finditer(left + re.escape(pat) + right, raw):
                    s, e = m.span()
                    if not free(s, e):
                        continue
                    if match == "alias" and pat.lower() in EVERYDAY and sentence_start(raw, s):
                        continue
                    prev = re.search(r"([A-Z][a-z'’-]+)\s+$", raw[max(0, s - 30):s])
                    if match == "alias" and prev and not sentence_start(raw, s - len(prev.group(0))) \
                            and prev.group(1) not in ent.canonical.split():
                        continue                    # "Moby Dick" is not "Dick Smith": another name or a title
                    nxt_word = re.match(r"\s+([A-Za-z]+)", raw[e:])
                    if ent.type == "name" and nxt_word and nxt_word.group(1).lower() in PRODUCT_WORDS:
                        continue                    # "Grace period", "Rose Gold theme": not the person
                    if ent.type == "name":
                        nxt = SURNAME.match(raw[e:])
                        if match == "exact" and nxt and len(ent.canonical.split()) == 1 \
                                and nxt.group(1).lower() not in EVERYDAY and free(s, e + nxt.end()):
                            e = e + nxt.end()           # "Brian" found before " O'Connell": the same person
                        if match == "alias" and nxt and nxt.group(1) not in ent.canonical.split():
                            # "Jennifer Santos" when only "Jennifer Lee" was detected: another person
                            e2 = e + nxt.end()
                            if free(s, e2):
                                other = self._new("name", raw[s:e2], confidence="unverified",
                                                  note=f"shares a name with {ent.entity_id}; not linked")
                                add(s, e2, {"kind": "name", "from": raw[s:e2],
                                            "to": match_case(raw, s, e2, "someone"), "source": "registry",
                                            "entity_id": other.entity_id, "match": "alias"}, other, "alias")
                            continue
                        to = match_case(raw, s, e, "someone")
                    else:
                        to = match_case(raw, s, e, ent.replacement) if ent.replacement else ""
                    add(s, e, {"kind": ent.type, "from": raw[s:e], "to": to, "source": "registry",
                               "entity_id": ent.entity_id, "match": match}, ent, match)
            # A bare first name owned by several people: remove other bare occurrences too, unlinked.
        for ent in self.entities:
            if ent.confidence == "ambiguous":
                for m in re.finditer(rf"(?<![\w]){re.escape(ent.canonical)}(?![\w])", raw):
                    s, e = m.span()
                    nxt = re.match(r"\s+[A-Z][a-z'’-]+\b", raw[e:])
                    if free(s, e) and not nxt and not (ent.canonical.lower() in EVERYDAY and sentence_start(raw, s)):
                        add(s, e, {"kind": "name", "from": raw[s:e], "to": match_case(raw, s, e, "someone"),
                                   "source": "registry", "entity_id": ent.entity_id, "match": "exact"}, ent, "exact")
        return new

    def patterns(self):
        """Every surface form the registry knows, for the residue check: (text, entity_id)."""
        out = []
        for ent in self.entities:
            out.append((ent.canonical, ent.entity_id))
            out += [(a, ent.entity_id) for a in ent.aliases]
            out += [(o.text.strip(" ,."), ent.entity_id) for o in ent.occurrences]
        seen, uniq = set(), []
        for p in out:
            if p[0] and p not in seen:
                seen.add(p)
                uniq.append(p)
        return uniq

    def to_json(self):
        return [e.to_json() for e in self.entities]
