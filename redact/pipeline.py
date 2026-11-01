"""The full tool, end to end. Every position refers to the original document, which is never
modified; edits are applied once, by core.apply_at (the single implementation).

    document
      -> chunks           paragraphs; long ones at sentence, then clause, then a hard word cap;
                          short fragments (headings) join the next paragraph
      -> local detection  the model, one chunk at a time; each reply read, validated and located;
                          per-chunk status, one retry for unreadable or cut-off replies
      -> rule merge       deterministic detectors over the whole document; rules win on overlap
      -> registry         entities across chunks; repeats and name parts found and removed
      -> redaction        core.apply_at
      -> validation       checks.validate on the cleaned text: residue, context risks, warnings

The model was trained on complaints up to about 270 words and stops editing partway through
much longer input, which is why chunks stay small. One paragraph per call measured best:
packing several unrelated paragraphs into one call made it miss names.
"""

import re
import time
import uuid
from dataclasses import asdict, dataclass, field

from . import checks
from .core import _find, apply_at, merge_rules_at, rule_problems
from .entities import Registry
from .normalize import normalize, normalize_with_map, strip_invisible, to_norm, to_raw, widen_over_tags
from .policy import PRESETS, Policy
from .prompt import read_reply


@dataclass
class Config:
    max_words: int = 150         # chunk size cap, in words (about 1.3 tokens per word in this data)
    fragment_words: int = 12     # paragraphs shorter than this join the next one
    max_tokens: int = 600        # reply limit; longest trained reply on the test set was 171 tokens
    retry_max_tokens: int = 1200 # second attempt after a cut-off reply
    large_edit_words: int = 12   # edits removing more words than this are flagged, not dropped
    policy: Policy = field(default_factory=lambda: PRESETS["standard"])


@dataclass
class ChunkResult:
    doc_id: str
    chunk_id: str
    start: int
    end: int
    status: str = "success"      # success | partial | truncated | unreadable | failed
    entities: list = field(default_factory=list)
    dropped: list = field(default_factory=list)
    truncated: bool = False
    attempts: list = field(default_factory=list)
    error: str = ""
    ms: float = 0.0

    @property
    def unchecked(self):
        return self.status in ("failed", "truncated", "unreadable")


@dataclass
class Report:
    doc_id: str
    raw: str
    chunks: list
    items: list
    registry: Registry
    text: str
    validation: dict
    model_ms: float

    @property
    def unchecked(self):
        return [c for c in self.chunks if c.unchecked]

    def to_json(self):
        return {
            "doc_id": self.doc_id,
            "length": len(self.raw),
            "status": self.validation["status"],
            "policy": self.validation.get("policy"),
            "text": self.text,
            "model_ms": round(self.model_ms),
            "chunks": [{k: v for k, v in asdict(c).items()} for c in self.chunks],
            "edits": [{**ed, "start": s, "end": e} for (s, e), ed in self.items],
            "entities": self.registry.to_json(),
            "validation": self.validation,
        }


# ---------- chunking ----------

SENTENCE_END = re.compile(r"[.!?]['\")\]]*$")
CLAUSE_END = re.compile(r"(?:[,;:]|\s[-–])$")
CONJUNCTIONS = {"and", "but", "so", "because", "then", "or", "while", "although", "since", "until"}


def _words(raw, s, e):
    return [(s + m.start(), s + m.end()) for m in re.finditer(r"\S+", raw[s:e])]


def _pack(raw, s, e, max_words, is_boundary):
    """Split raw[s:e] at word boundaries where is_boundary(word_index) holds, packing greedily
    so each piece stays within max_words where possible. Returns pieces (some may be too long
    if no boundary exists; the caller splits those further)."""
    words = _words(raw, s, e)
    pieces, start_i, last_cut = [], 0, None
    for i in range(len(words)):
        if is_boundary(words, i):
            last_cut = i
        if i - start_i + 1 >= max_words and last_cut is not None and last_cut >= start_i:
            pieces.append((words[start_i][0], words[last_cut][1]))
            start_i, last_cut = last_cut + 1, None
    if start_i < len(words):
        pieces.append((words[start_i][0], words[-1][1]))
    return pieces


def _hard_split(raw, s, e, max_words):
    """Last resort: cut every max_words words, never between two capitalized words (a name)."""
    words = _words(raw, s, e)
    pieces, i = [], 0
    while i < len(words):
        j = min(i + max_words, len(words))
        if j < len(words):
            k = j
            while k > i + 1 and raw[words[k - 1][0]].isupper() and raw[words[k][0]].isupper() and j - k < 3:
                k -= 1
            j = k
        pieces.append((words[i][0], words[j - 1][1]))
        i = j
    return pieces


def _split_long(raw, s, e, max_words):
    if len(_words(raw, s, e)) <= max_words:
        return [(s, e)]
    out = []
    by_sentence = _pack(raw, s, e, max_words, lambda w, i: bool(SENTENCE_END.search(raw[w[i][0]:w[i][1]])))
    for ps, pe in by_sentence:
        if len(_words(raw, ps, pe)) <= max_words:
            out.append((ps, pe))
            continue

        def clause(w, i):
            tok = raw[w[i][0]:w[i][1]]
            nxt = raw[w[i + 1][0]:w[i + 1][1]].lower() if i + 1 < len(w) else ""
            return bool(CLAUSE_END.search(tok)) or nxt in CONJUNCTIONS
        for cs, ce in _pack(raw, ps, pe, max_words, clause):
            out += _hard_split(raw, cs, ce, max_words) if len(_words(raw, cs, ce)) > max_words else [(cs, ce)]
    return out


def chunks(raw, config=None):
    """(start, end) spans of raw, in order, covering every non-space character."""
    cfg = config or Config()
    pieces = []
    for para in re.finditer(r"\S(?:.*?\S)?(?=\s*\n\s*\n|\s*$)", raw, re.S):
        pieces += _split_long(raw, para.start(), para.end(), cfg.max_words)
    groups = []
    for s, e in pieces:
        if groups and len(raw[groups[-1][0]:groups[-1][1]].split()) < cfg.fragment_words \
                and len(raw[groups[-1][0]:e].split()) <= cfg.max_words:
            groups[-1] = (groups[-1][0], e)
        else:
            groups.append((s, e))
    return groups


# ---------- local detection ----------

def _call(model, text, max_tokens):
    """Models may offer run(text, max_tokens) -> (text, finish_reason); plain callables work too."""
    if hasattr(model, "run"):
        return model.run(text, max_tokens=max_tokens)
    reply = model(text)
    return (reply if isinstance(reply, str) else reply[0]), None


PERSON_NOUNS = set("""someone somebody person people coworker co-worker colleague teammate employee staff member
customer client patient guest passenger caller agent manager supervisor boss lead head director officer doctor nurse
teacher coach chef engineer technician driver guard cashier owner partner professor sergeant foreman dispatcher trainer
admin housekeeper purser steward attendant receptionist accountant analyst developer designer vet dentist pharmacist
cook waiter server bartender rider courier clerk auditor specialist representative rep coordinator associate intern
contractor worker captain pilot mechanic operator planner buyer seller recruiter teller banker lawyer attorney
paralegal secretary assistant executive ceo cto cfo coo vp founder principal dean registrar lecturer instructor tutor
librarian janitor cleaner porter hr security friend relative""".split())
NEUTRAL = set("""a an the my our your his her their they them he she him it one another other others same new
former senior junior""".split())
# Mild words and Filipino particles the model sometimes marks as curses; GUIDELINES.md keeps them.
NOT_PROFANITY = set("""damn dammit hell crap crappy sucks suck idiot idiots stupid dumb useless ridiculous freaking frigging
heck jeez bwisit leche bobo boba pucha lintik hay naku grabe talaga naman lang din daw pa na ano kasi sana yung ung
nga""".split())
CALLED = re.compile(r"(?i)\b(?:product|app|application|tool|software|system|platform|brand|model|feature|"
                    r"service|bot|device|plan|module)\s+(?:is\s+|was\s+)?(?:called|named)\s+$")
PRONOUNS = {"he", "she", "him", "her", "his", "hers", "they", "them", "their", "theirs", "i", "me", "my", "we",
            "us", "our", "you", "your", "it", "you're", "youre", "you’re", "ur", "u", "ya", "yall", "y'all",
            "you'll", "you've", "youve", "yours", "yourself", "i'm", "im", "he's", "she's", "they're"}
VERB_AFTER = {"the", "a", "an", "you", "we", "it", "this", "that", "there", "my", "our", "your", "i", "me", "us"}
PRODUCT_NOUNS = set("""theme banner notice page button plan package edition mode color colour collection sale promo
feature template app menu tab screen setting settings option period widget tier bundle""".split())
SURNAME_TAIL = re.compile(r"[ \t]+((?:O['’]|Mc|Mac)?[A-Z][a-z'’]+(?:-[A-Z][a-z'’]+)?)\b")
VERSION = re.compile(r"(?i)^(?:[A-Za-z][\w.+-]*\s+)?(?:(?:version|ver|v)\.?\s*)?\d+(?:\.\d+){1,3}(?:[-.][a-z0-9]+)?$"
                     r"|^0x[0-9a-f]+$")
WORK_ITEM = re.compile(r"(?i)^(?:the\s+|our\s+)?(?:sprint|release|build|phase|milestone|iteration|epic|"
                       r"version|patch|quarter|q[1-4]|fy)\s*-?\s*\d{1,4}$")
MONTHS = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
          r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.?")
# Months stay with the model: "told her in March" or "since my operation in August" can date an
# event that identifies the writer. These never do:
BARE_TIME = re.compile(r"(?i)^(?:(?:in|during|by|last|next|this|the|our)\s+)?q[1-4](?:\s+(?:report|results|review|"
                       r"numbers|targets?|plan|close))?$"
                       r"|^(?:on\s+)?day\s+\d{1,3}$|^\d{1,2}(?::\d\d)?\s?(?:am|pm)$"
                       r"|^(?:a\s+few|\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
                       r"(?:days?|weeks?|months?)\s+(?:ago|late|early|later)$")
SOFTWARE_VERSION = re.compile(r"(?i)^(?:chrome|firefox|safari|edge|opera|windows|win|ios|ipados|android|macos|os x|"
                              r"ubuntu|debian|office|excel|word|outlook|teams|python|java|node(?:\.js)?|php|ruby|go|"
                              r"rust|postgres(?:ql)?|mysql|sap|salesforce)\s+v?\d+(?:\.\d+)*$")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")


def sanity(raw, s, e, ed):
    """Checks on a model edit before it is used. Returns (edit or None, note). Dropped edits are
    reported, never silent; a rewritten replacement is marked."""
    from .entities import EVERYDAY, match_case, sentence_start
    frm = ed["from"].strip()
    after = raw[e:e + 40].lstrip()
    next_word = re.match(r"[A-Za-z']+", after)
    next_word = next_word.group(0) if next_word else ""
    if ed["kind"] != "name" and SOFTWARE_VERSION.match(re.sub(r"^(?:the|a|an)\s+", "", frm, flags=re.I)):
        return None, "a software name and version is technical, not personal"
    if ed["kind"] != "name" and VERSION.match(re.sub(r"^(?:the|a)\s+", "", frm, flags=re.I)) \
            and re.search(r"\d+\.\d+", frm):
        return None, "version or error code is technical, not personal"
    if ENV_NAME.match(frm):
        return None, "a configuration variable name is not personal"
    if ed["kind"] == "detail" and WORK_ITEM.match(frm):
        return None, "a numbered work item (sprint, release, build) is not personal"
    if ed["kind"] in ("detail", "place") and BARE_TIME.match(frm):
        return None, "an ordinary time reference (a quarter, a time of day, '3 weeks ago') is not identifying"
    if ed["kind"] in ("detail", "place") and re.fullmatch(r"(?:[A-Za-z]\W*\s*){2,}", frm) and \
            all(len(w) == 1 for w in re.findall(r"[A-Za-z]+", frm)):
        return None, "a run of single letters identifies no one"
    to = ed.get("to", "")
    if re.search(r"[^\x00-\x7f]", to) and not re.search(r"\[[^\]]+\]", to):
        # The model writes English replacements; anything else is invented ("Москва" -> "Мні").
        neutral = {"name": "someone", "place": "another place"}.get(ed["kind"], "")
        ed = {**ed, "to": neutral, "rewritten": to}
    if ed["kind"] == "curse" and frm.lower().strip(".,!?") in NOT_PROFANITY:
        return None, f"'{frm}' is not strong profanity; the guidelines keep it"
    if ed["kind"] == "name" and len(frm.split()) == 1:
        from .profanity import PROTECTED
        if PROTECTED.match(frm.lower()):
            return None, f"'{frm}' is an ordinary word, not a name"
    if ed["kind"] == "name" and CALLED.search(raw[max(0, s - 45):s]):
        return None, f"'{frm}' is the name of a product or tool, not a person"
    if ed["kind"] == "name" and re.sub(r"[.\s\-_]", "", frm.lower()) in PRONOUNS | {"youre"}:
        return None, f"'{frm}' is a pronoun and identifies nobody"
    if ed["kind"] == "name":
        words = frm.split()
        if len(words) == 1 and frm.lower() in EVERYDAY and sentence_start(raw, s) and next_word.lower() in VERB_AFTER:
            return None, f"'{frm}' opens a sentence as a verb, not a name"
        if next_word.lower() in PRODUCT_NOUNS and all(w[:1].isupper() for w in words):
            return None, f"'{frm} {next_word}' reads as a product or feature name"
        bare = re.sub(r"^(?:the|a|an|our|my)\s+", "", frm, flags=re.I).split()
        if len(bare) >= 2 and bare[-1].lower() in PRODUCT_NOUNS and all(w[:1].isupper() for w in bare[:-1]):
            return None, f"'{frm}' reads as a product or feature name"
        # A surname right after the edited first name ("Brian" + " O'Connell") belongs to it.
        tail = SURNAME_TAIL.match(raw[e:])
        if tail and len(words) <= 2:
            surname = tail.group(1)
            ends_word = raw[e + tail.end():e + tail.end() + 1] in ("", " ", ",", ".", "<", "\n", ")", ";", ":")
            marked = surname.startswith(("O'", "O’", "Mc", "Mac")) or "-" in surname
            if surname.lower() not in EVERYDAY | VERB_AFTER and (marked or ends_word):
                ed = {**ed, "from": raw[s:e + tail.end()], "extended": surname}
                e += tail.end()
        to_words = [w.strip(".,'’").lower() for w in ed.get("to", "").split()]
        chunk_words = {w.lower() for w in re.findall(r"[A-Za-z'-]+", raw)}
        has_person = any(w in PERSON_NOUNS for w in to_words)
        ok = all(w in NEUTRAL or w in PERSON_NOUNS for w in to_words) or \
            (has_person and all(w in NEUTRAL or w in PERSON_NOUNS or w in chunk_words for w in to_words))
        if to_words and not ok:
            return {**ed, "to": match_case(raw, s, e, "someone"), "rewritten": ed["to"]}, \
                f"replacement '{ed['to']}' does not describe a person; used 'someone'"
    if ed["kind"] == "detail":
        bare = re.sub(r"^(?:the|a|an|our|my)\s+", "", frm, flags=re.I).split()
        if len(bare) >= 2 and bare[-1].lower() in PRODUCT_NOUNS and all(w[:1].isupper() for w in bare[:-1]):
            return None, f"'{frm}' reads as a product or feature name"
    to = ed.get("to", "")
    if to and to[0].islower() and not to.startswith("[") and sentence_start(raw, s) and not raw[s:e].islower():
        ed = {**ed, "to": to[0].upper() + to[1:]}
    return ed, ""


def locate_chunk(raw, s, e, edits, large_words):
    """Validate and position one chunk's edits. Returns (items, dropped)."""
    items, dropped, cursor = [], [], s
    for ed in edits:
        bad = rule_problems(ed)
        if bad:
            dropped.append({"edit": ed, "reason": "; ".join(bad)})
            continue
        hit = _find(raw[:e], ed["from"], cursor) or _find(raw[:e], ed["from"], s)
        if not hit or hit[0] < s:
            dropped.append({"edit": ed, "reason": "text not found in this chunk"})
            continue
        if any(hit[0] < b and a < hit[1] for (a, b), _ in items):
            dropped.append({"edit": ed, "reason": "overlaps another edit in this chunk"})
            continue
        checked, note = sanity(raw, hit[0], hit[1], ed)
        if checked is None:
            dropped.append({"edit": ed, "reason": note})
            continue
        if checked["from"] != ed["from"]:         # extended (a surname after a first name)
            hit = (hit[0], hit[0] + len(checked["from"]))
            if hit[1] > e or any(hit[0] < b and a < hit[1] for (a, b), _ in items):
                hit, checked = (hit[0], hit[0] + len(ed["from"])), {**checked, "from": ed["from"]}
        ed = {**checked, "source": "model"}
        if len(ed["from"].split()) > large_words:
            ed["large"] = True
        items.append((hit, ed))
        cursor = hit[1]
    items.sort(key=lambda x: x[0][0])
    return items, dropped


def _halves(raw, s, e):
    """Split raw[s:e] into two parts at the sentence or clause boundary nearest the middle.
    None if there is no boundary (a single short clause)."""
    words = _words(raw, s, e)
    if len(words) < 6:
        return None
    mid = len(words) // 2
    for test in (SENTENCE_END, CLAUSE_END):
        cuts = [i for i in range(1, len(words) - 1) if test.search(raw[words[i][0]:words[i][1]])]
        if cuts:
            i = min(cuts, key=lambda c: abs(c - mid))
            return [(s, words[i][1]), (words[i + 1][0], e)]
    return [(s, words[mid - 1][1]), (words[mid][0], e)]


def _attempt(model, raw, s, e, limit, res, label):
    t = time.perf_counter()
    try:
        text, finish = _call(model, raw[s:e], limit)
    except Exception as err:              # a crash in inference must not read as "no PII"
        res.ms += (time.perf_counter() - t) * 1000
        res.attempts.append({"attempt": label, "state": "error", "error": str(err)})
        return [], "error", f"model error: {err}"
    res.ms += (time.perf_counter() - t) * 1000
    edits, state, err = read_reply(text)
    if state != "ok" and finish == "length":
        state = "cut"
    res.attempts.append({"attempt": label, "state": state, "max_tokens": limit, "finish": finish,
                         "span": [s, e]})
    return edits, state, err


def process_chunk(model, raw, doc_id, chunk_id, s, e, cfg):
    """One chunk, with one retry. A cut-off reply is retried with a larger token limit. An
    unreadable reply is retried on the chunk split in two: decoding is greedy, so the same input
    would give the same broken reply. Complete edits from a broken reply are kept (they still
    protect someone), but the chunk is then reported as not fully checked."""
    res = ChunkResult(doc_id, chunk_id, s, e)
    edits, state, err = _attempt(model, raw, s, e, cfg.max_tokens, res, 1)
    salvage = list(edits) if state != "ok" else []
    if state == "cut":
        edits, state, err = _attempt(model, raw, s, e, cfg.retry_max_tokens, res, 2)
        if state != "ok":
            salvage = edits if len(edits) > len(salvage) else salvage
            final = "truncated" if state == "cut" else ("failed" if state == "error" else "unreadable")
    elif state in ("unreadable", "error"):
        parts = _halves(raw, s, e) if state == "unreadable" else None
        if parts:
            got, states, errs = [], [], []
            for n, (ps, pe) in enumerate(parts, 1):
                ed, st, er = _attempt(model, raw, ps, pe, cfg.max_tokens, res, f"2.{n}")
                got += ed
                states.append(st)
                errs.append(er)
            if all(st == "ok" for st in states):
                edits, state = got, "ok"
            else:
                salvage = salvage + got
                state, err = "unreadable", "; ".join(x for x in errs if x) or err
        else:
            edits, state, err2 = _attempt(model, raw, s, e, cfg.max_tokens, res, 2)
            err = err2 or err
            if state != "ok":
                salvage = edits if len(edits) > len(salvage) else salvage
        if state != "ok":
            final = "failed" if state == "error" and not salvage else "unreadable"
    if state == "ok":
        res.entities, res.dropped = locate_chunk(raw, s, e, edits, cfg.large_edit_words)
        res.status = "partial" if res.dropped else "success"
        return res
    res.entities, res.dropped = locate_chunk(raw, s, e, salvage, cfg.large_edit_words)
    res.status, res.error, res.truncated = final, err, final == "truncated"
    return res


# ---------- the whole document ----------

def clean(model, raw, config=None, doc_id=None, seed_items=None, deadline=None):
    """The whole tool. Detection runs on a normalized view (Unicode fonts, lookalike letters,
    invisible characters, HTML entities folded: redact/normalize.py); edits are mapped back and
    applied to the original text, and invisible characters are removed from the output."""
    cfg = config or Config()
    norm, spans = normalize_with_map(raw)
    if spans is None:
        return _clean(model, raw, cfg, doc_id, seed_items, deadline)
    nseeds = [(to_norm(spans, s, e), ed) for (s, e), ed in seed_items or []]
    rep = _clean(model, norm, cfg, doc_id, nseeds, deadline)
    items = []
    for (s, e), ed in rep.items:
        rs, re_ = widen_over_tags(raw, *to_raw(spans, s, e))
        items.append(((rs, re_), {**ed, "from": raw[rs:re_], **({"normalized": ed["from"]} if raw[rs:re_] != ed["from"] else {})}))
    for c in rep.chunks:
        c.start, c.end = to_raw(spans, c.start, c.end)
        c.entities = [(to_raw(spans, *span), ed) for span, ed in c.entities]
    for ent in rep.registry.entities:
        for occ in ent.occurrences:
            occ.start, occ.end = to_raw(spans, occ.start, occ.end)
    text = strip_invisible(apply_at(raw, items))
    validation = checks.validate(normalize(text), items, rep.registry, rep.chunks, cfg.large_edit_words, cfg.policy)
    return Report(rep.doc_id, raw, rep.chunks, items, rep.registry, text, validation, rep.model_ms)


def _clean(model, raw, config=None, doc_id=None, seed_items=None, deadline=None):
    """seed_items: ((start, end), edit) pairs known before the model runs (for example a whole
    form field the caller declared a name); they join the rule merge and the registry, so the
    same value is found elsewhere in the document. deadline: a time.monotonic() value; chunks
    not started by then are marked failed (never skipped as if clean)."""
    cfg = config or Config()
    doc_id = doc_id or uuid.uuid4().hex[:12]
    results = []
    for n, (s, e) in enumerate(chunks(raw, cfg), 1):
        cid = f"{doc_id}-c{n:03d}"
        if deadline is not None and time.monotonic() > deadline:
            results.append(ChunkResult(doc_id, cid, s, e, status="failed", error="time limit reached before this part"))
            continue
        results.append(process_chunk(model, raw, doc_id, cid, s, e, cfg))

    def chunk_of(pos):
        for c in results:
            if c.start <= pos < c.end:
                return c.chunk_id
        return ""

    items = [it for c in results for it in c.entities]
    for (s, e), ed in seed_items or []:
        # A declared value wins over model edits inside it: a model edit on "John" must not leave
        # "Smith" of a declared name field showing.
        items = [it for it in items if not (it[0][0] < e and s < it[0][1])]
        items.append(((s, e), {**ed, "source": ed.get("source", "seed")}))
    items.sort(key=lambda x: x[0][0])
    items = merge_rules_at(raw, items, cfg.policy)
    registry = Registry.build(raw, items, chunk_of)
    items = sorted(items + registry.propagate(raw, items, chunk_of), key=lambda x: x[0][0])
    for n, ((s, e), ed) in enumerate(items, 1):
        ed["id"] = f"e{n}"
        if len(ed["from"].split()) > cfg.large_edit_words:
            ed["large"] = True
    text = apply_at(raw, items)
    validation = checks.validate(text, items, registry, results, cfg.large_edit_words, cfg.policy)
    return Report(doc_id, raw, results, items, registry, text, validation, sum(c.ms for c in results))


def apply_selection(report, enabled_ids, config=None):
    """Re-apply only the edits the writer kept, and re-validate the result. The writer's choices
    never change how an edit is applied: this calls the same apply_at."""
    cfg = config or Config()
    keep = set(enabled_ids)
    items = [(span, ed) for span, ed in report.items if ed["id"] in keep]
    text = strip_invisible(apply_at(report.raw, items))
    return text, checks.validate(normalize(text), items, report.registry, report.chunks, cfg.large_edit_words,
                                 cfg.policy)
