"""The full tool: chunk the text, ask the model per chunk, add the rule nets, apply.

The model was trained on complaints up to about 270 words and quietly stops editing on much
longer input, so text is split into paragraphs, and long paragraphs at sentence ends.
"""

import re
import time

from bench_v1.core_v1 import _find, apply_at, merge_rules_at, rule_problems
from redact.prompt import parse_reply

MAX_WORDS = 150


def _pieces(raw):
    """Paragraph spans, with paragraphs over MAX_WORDS split at sentence ends."""
    out = []
    for para in re.finditer(r"\S(?:.*?\S)?(?=\s*\n\s*\n|\s*$)", raw, re.S):
        s, e = para.start(), para.end()
        if len(raw[s:e].split()) <= MAX_WORDS:
            out.append((s, e))
            continue
        start, words = s, 0
        for m in re.finditer(r"\S+", raw[s:e]):
            words += 1
            end = s + m.end()
            if words >= MAX_WORDS and re.search(r"[.!?]['\")]?$", m.group(0)):
                out.append((start, end))
                nxt = re.search(r"\S", raw[end:e])
                start, words = (end + nxt.start(), 0) if nxt else (e, 0)
        if start < e:
            out.append((start, e))
    return out


FRAGMENT_WORDS = 12


def chunks(raw):
    """(start, end) spans of raw: one paragraph each (long ones split at sentence ends).

    The model edits best one paragraph at a time; packing several unrelated paragraphs into one
    call made it miss names. A short fragment such as a heading joins the paragraph after it,
    so the model never sees a few words with no context."""
    groups = []
    for s, e in _pieces(raw):
        if groups and len(raw[groups[-1][0]:groups[-1][1]].split()) < FRAGMENT_WORDS:
            groups[-1] = (groups[-1][0], e)
        else:
            groups.append((s, e))
    return groups


def model_items(raw, s, e, reply):
    """Edits from one chunk's reply, as ((start, end), edit) in full-text positions."""
    items, cursor = [], s
    for ed in parse_reply(reply) or []:
        if rule_problems(ed):
            continue
        hit = _find(raw[:e], ed["from"], cursor)
        if hit:
            items.append((hit, ed))
            cursor = hit[1]
    return items


def clean(model, raw):
    """Returns (cleaned text, [((start, end), edit)], milliseconds spent in the model)."""
    items, ms = [], 0.0
    for s, e in chunks(raw):
        t = time.perf_counter()
        reply = model(raw[s:e])
        ms += (time.perf_counter() - t) * 1000
        items += model_items(raw, s, e, reply)
    items = merge_rules_at(raw, items)
    return apply_at(raw, items), items, ms
