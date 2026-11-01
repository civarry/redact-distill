"""Privacy orchestration: from a submission to a decision.

    data (text or JSON) -> string fields, each with its path
      -> one document of the fields (so a name in customer_name and in message is one entity)
         declared fields become seed detections; rules_only fields skip the model
      -> engine analysis (detections, registry, per-chunk status)
      -> policy transform per category: keep | natural | redact | tokenize
      -> validation of the exact output that would be delivered
      -> decision: completed | needs_review | blocked

Fail closed: an incomplete analysis, leftover direct PII, or an error anywhere means "blocked",
and a blocked result carries no sanitized data at all, so nothing partial can be forwarded.
"""

import copy
import re
import time
from dataclasses import dataclass, field

from redact import checks
from redact.core import apply_at, merge_rules_at
from redact.normalize import normalize, normalize_with_map, strip_invisible, to_raw

SEP = "\n\n"
MARKER_CATEGORY = {
    "[email removed]": "EMAIL", "[phone removed]": "PHONE", "[ID removed]": "ID", "[card removed]": "CARD",
    "[secret removed]": "SECRET", "[IP removed]": "IP", "[address removed]": "ADDRESS",
    "[username removed]": "USERNAME", "[birth date removed]": "DOB", "[salary removed]": "SALARY",
    "[money removed]": "SALARY", "[date removed]": "DATE", "[account removed]": "ID",
    "[device removed]": "ID", "[location removed]": "ADDRESS",
}
KIND_CATEGORY = {"name": "PERSON", "place": "LOCATION", "detail": "DETAIL", "curse": "PROFANITY"}
ENTITY_PREFIX_CATEGORY = {"PERSON": "PERSON", "PLACE": "LOCATION", "DETAIL": "DETAIL"}
CATEGORY_KIND = {"PERSON": "name", "LOCATION": "place", "DETAIL": "detail"}


class InputError(ValueError):
    """The submission can't be processed as given (too large, too deep, too many fields)."""


def category_of(ed):
    if ed.get("category"):
        return ed["category"]
    to = ed.get("to", "")
    if to in MARKER_CATEGORY:
        return MARKER_CATEGORY[to]
    m = re.fullmatch(r"\[(.+) removed\]", to)
    if m:
        return "ID" if "id" in m.group(1).lower() else "DETAIL"
    return KIND_CATEGORY.get(ed.get("kind"), "DETAIL")


def collect_fields(data, settings, path="", depth=0, out=None):
    """String leaves as (path, value). Other values pass through untouched."""
    out = [] if out is None else out
    if depth > settings.max_depth:
        raise InputError(f"data is nested more than {settings.max_depth} levels deep")
    if isinstance(data, str):
        out.append((path, data))
    elif isinstance(data, dict):
        for k, v in data.items():
            collect_fields(v, settings, f"{path}.{k}" if path else str(k), depth + 1, out)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            collect_fields(v, settings, f"{path}[{i}]", depth + 1, out)
    if len(out) > settings.max_fields:
        raise InputError(f"data has more than {settings.max_fields} text fields")
    return out


def set_path(data, path, value):
    if path == "":
        return value
    parts = re.findall(r"[^.\[\]]+|\[\d+\]", path)
    node = data
    for i, p in enumerate(parts):
        last = i == len(parts) - 1
        key = int(p[1:-1]) if p.startswith("[") else p
        if last:
            node[key] = value
        else:
            node = node[key]
    return data


@dataclass
class Outcome:
    status: str                       # completed | needs_review | blocked
    sanitized: object = None
    reasons: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    detections: list = field(default_factory=list)
    chunks: list = field(default_factory=list)
    entities_detected: int = 0
    entities_redacted: int = 0
    forwardable: bool = False
    engine_ms: float = 0.0
    total_ms: float = 0.0


def _replacement(action, category, ed, tokens):
    if action == "redact":
        return f"[{category}]"
    if action == "tokenize":
        return tokens(category, ed)
    return None


def sanitize(engine, policy, data, settings, preserve_structure=True):
    t0 = time.monotonic()
    fields = collect_fields(data, settings)
    total = sum(len(v) for _, v in fields)
    if total > settings.max_input_chars:
        raise InputError(f"text totals {total:,} characters; the limit is {settings.max_input_chars:,}")

    # One document for the model; rules_only fields are handled apart.
    model_fields, rules_fields, seeds, doc, pos = [], [], [], [], 0
    for path, value in fields:
        rule = policy.field_rule(path) if path else None
        if rule == "rules_only":
            rules_fields.append((path, value))
            continue
        if doc:
            doc.append(SEP)
            pos += len(SEP)
        start = pos
        doc.append(value)
        pos += len(value)
        model_fields.append((path, start, pos))
        if rule and value.strip():
            s = start + len(value) - len(value.lstrip())
            e = start + len(value.rstrip())
            seeds.append(((s, e), {"kind": CATEGORY_KIND.get(rule, "contact"), "from": value.strip(), "to": "",
                                    "category": rule, "source": "field"}))
    text = "".join(doc)

    deadline = t0 + settings.max_seconds
    report = None
    if text.strip():
        report = engine.analyze(text, policy.rules, seed_items=seeds, deadline=deadline)

    # Consistent tokens within the request: one number per entity (registry id) or per value.
    counters, assigned = {}, {}

    def tokens(category, ed):
        key = ed.get("entity_id") or (category, re.sub(r"\W", "", ed["from"]).lower())
        if key not in assigned:
            counters[category] = counters.get(category, 0) + 1
            assigned[key] = f"[{category}_{counters[category]:03d}]"
        return assigned[key]

    detections, applied, out_fields = [], [], {}

    def plan(raw, items, offset, path):
        """Turn detections inside one field into the edits the policy asks for."""
        edits = []
        for (s, e), ed in items:
            cat = category_of(ed)
            action = policy.action_for(cat)
            detections.append({"path": path, "category": cat, "action": action, "start": s - offset,
                               "end": e - offset, "source": ed.get("source", "model"),
                               "entity_id": ed.get("entity_id")})
            if action == "keep":
                continue
            to = _replacement(action, cat, ed, tokens)
            if to is None:                    # natural: the engine's minimal edit
                to = ed["to"] if ed.get("source") not in ("field",) else f"[{cat}]"
            edits.append(((s - offset, e - offset), {**ed, "to": to, "category": cat}))
        return edits

    if report is not None:
        for path, fs, fe in model_fields:
            inside = []
            for (s, e), ed in report.items:
                cs, ce = max(s, fs), min(e, fe)
                if cs >= ce:
                    continue
                if (cs, ce) != (s, e):        # a detection spanning two fields: split it, never drop it
                    ed = {**ed, "from": text[cs:ce], "category": category_of(ed), "split": True}
                    if policy.action_for(ed["category"]) == "natural":
                        ed["to"] = f"[{ed['category']}]"
                inside.append(((cs, ce), ed))
            edits = plan(text, inside, fs, path)
            applied += edits
            out_fields[path] = strip_invisible(apply_at(text[fs:fe], edits))
    else:
        for path, fs, fe in model_fields:
            out_fields[path] = text[fs:fe]

    for path, value in rules_fields:
        norm, spans = normalize_with_map(value)       # rules run on the normalized view too
        items = [((to_raw(spans, s, e)), {**ed, "from": value[slice(*to_raw(spans, s, e))]})
                 for (s, e), ed in merge_rules_at(norm, [], policy.rules)]
        edits = plan(value, items, 0, path)
        applied += edits
        out_fields[path] = strip_invisible(apply_at(value, edits))

    # Validate exactly what would be delivered.
    ordered = [out_fields[p] for p, _ in fields]
    clean_doc = SEP.join(ordered)
    chunk_results = report.chunks if report is not None else []
    registry = report.registry if report is not None else _EmptyRegistry()
    v = checks.validate(normalize(clean_doc), applied, registry, chunk_results, 12, policy.rules)
    kept = {c for c in ("PROFANITY", "DATE", "SALARY", "DETAIL", "LOCATION", "PERSON") if policy.action_for(c) == "keep"}

    def direct_category(d):
        if d.get("entity_id"):
            return ENTITY_PREFIX_CATEGORY.get(d["entity_id"].split("_")[0], "DETAIL")
        if d.get("category") == "profanity":
            return "PROFANITY"
        return MARKER_CATEGORY.get(d.get("marker"), "DETAIL")
    direct = [d for d in v["direct"] if direct_category(d) not in kept]

    outcome = Outcome(status="completed")
    outcome.chunks = [{"chunk_id": c.chunk_id, "status": c.status, "attempts": len(c.attempts),
                       "error": c.error} for c in chunk_results]
    outcome.entities_detected = len(detections)
    outcome.entities_redacted = len(applied)
    outcome.detections = detections
    outcome.engine_ms = report.model_ms if report is not None else 0.0

    if v["unchecked_chunks"]:
        outcome.reasons.append({"code": "incomplete_processing",
                                "detail": f"{len(v['unchecked_chunks'])} part(s) could not be fully analyzed",
                                "chunks": [c["chunk_id"] for c in v["unchecked_chunks"]]})
    if direct:
        cats = sorted({direct_category(d) for d in direct})
        outcome.reasons.append({"code": "residual_pii", "detail": "identifying values remain after sanitization",
                                "categories": cats})

    review = []
    if v["combination"] and "combination" in policy.review_triggers:
        review.append({"code": "combination", "detail": v["combination"]["message"],
                       "examples": [i["text"] for i in v["indirect"]][:6]})
    if v["likely_names"] and "likely_name" in policy.review_triggers:
        review += [{"code": "likely_name", "detail": n["message"]} for n in v["likely_names"]]
    if v["large_edits"] and "large_edit" in policy.review_triggers:
        review.append({"code": "large_edit", "detail": f"{len(v['large_edits'])} edit(s) removed more than 12 words"})
    if v["special"] and "special_category" in policy.review_triggers:
        kinds = sorted({s["category"] for s in v["special"]})
        review.append({"code": "special_category", "detail": "sensitive personal data mentioned: " + ", ".join(kinds)})
    if v["possible_names"] and "possible_name" in policy.review_triggers:
        review.append({"code": "possible_name", "detail": "capitalized words not removed: " +
                       ", ".join(p["text"] for p in v["possible_names"])})
    outcome.warnings = review + [{"code": "organizational", "detail": f"{o['category']}: {o['text']}"}
                                 for o in v["organizational"]]

    if outcome.reasons:
        outcome.status = "blocked"
    elif review and policy.on_review == "block":
        outcome.status = "blocked"
        outcome.reasons.append({"code": "review_required", "detail": "the policy blocks submissions with warnings"})
    elif (review and policy.on_review == "hold") or policy.manual_review_required:
        outcome.status = "needs_review"

    if outcome.status != "blocked":
        result = copy.deepcopy(data)
        if preserve_structure or not isinstance(data, (dict, list)):
            for path, _ in fields:
                result = set_path(result, path, out_fields[path])
        else:
            result = {path: out_fields[path] for path, _ in fields}
        outcome.sanitized = result
    outcome.forwardable = outcome.status == "completed" and policy.forwarding_allowed
    outcome.total_ms = (time.monotonic() - t0) * 1000
    return outcome


class _EmptyRegistry:
    entities = []

    def patterns(self):
        return []
