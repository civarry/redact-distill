"""A normalized view of the text for detection, with a map back to the original.

Text that looks normal to a person can defeat pattern matching: Unicode "fonts" (𝐦𝐨𝐭𝐡𝐞𝐫,
ｍｏｔｈｅｒ, ⓜⓞⓣⓗⓔⓡ), small capitals, lookalike letters from other scripts (Cyrillic о in a Latin
word), invisible characters inside a word or a phone number, diacritics, and HTML entities or
tags. Detection runs on a normalized copy; every normalized character remembers the span of the
original it came from, so edits are mapped back and applied to the ORIGINAL text, which is never
rewritten.

Steps, per character:
- invisible and format characters (zero-width space, joiners, soft hyphen, BOM...) are skipped;
- HTML entities (&#109; &amp;) are decoded and simple tags (<b>, </span>) skipped;
- NFKC folds compatibility forms (math alphabets, fullwidth, circled, superscripts, ligatures);
- diacritics are dropped (fûck -> fuck);
- small capitals map to letters;
- in a word that mixes Latin with lookalikes from Cyrillic or Greek, the lookalikes map to Latin.
  A word written entirely in another script is left alone, so Russian or Greek text is not
  turned into Latin gibberish.
"""

import html
import re
import unicodedata

EXTRA_INVISIBLE = {"͏", "ᅟ", "ᅠ", "ㅤ", "⠀", "᠎", "­"}
SMALL_CAPS = dict(zip("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ", "abcdefghijklmnoprstuvwyz"))
SMALL_CAPS.update({"ǫ": "q", "ı": "i", "ȷ": "j", "ℓ": "l"})
CONFUSABLE = {
    # Cyrillic
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
    "ԁ": "d", "һ": "h", "ӏ": "l", "ԛ": "q", "ԝ": "w", "ꞩ": "s", "ɡ": "g",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "У": "Y", "І": "I", "Ј": "J", "Ѕ": "S",
    # Greek
    "ο": "o", "α": "a", "ε": "e", "ρ": "p", "ν": "v", "τ": "t", "ι": "i", "κ": "k", "χ": "x", "υ": "u",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O",
    "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
}
PERCENT = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
ESCAPE = re.compile(r"(?:\\x[0-9A-Fa-f]{2}|\\u[0-9A-Fa-f]{4})+")
ENTITY = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z]{2,10});")
TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]{0,10}(?:\s[^<>]{0,80})?/?>")
SUSPECT = re.compile(r"[^\x00-\x7f]|&#|&[a-zA-Z]{2,10};|</?[a-zA-Z]|%[0-9A-Fa-f]{2}|\\[xu][0-9A-Fa-f]{2}")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")


def invisible(ch):
    return unicodedata.category(ch) == "Cf" or ch in EXTRA_INVISIBLE


def normalize_with_map(raw):
    """(normalized text, spans): spans[i] is the (start, end) of the original text that produced
    normalized character i. Plain ASCII text comes back unchanged with an identity map."""
    if not SUSPECT.search(raw):
        return raw, None
    out, spans, i = [], [], 0
    while i < len(raw):
        m = ENTITY.match(raw, i) if raw[i] == "&" else None
        if m:
            decoded = html.unescape(m.group(0))
            if decoded != m.group(0):
                for ch in decoded:
                    out.append(ch)
                    spans.append((m.start(), m.end()))
                i = m.end()
                continue
        m = PERCENT.match(raw, i) if raw[i] == "%" else (ESCAPE.match(raw, i) if raw[i] == "\\" else None)
        if m:
            decoded = _decode(m.group(0))
            if decoded:
                for ch in decoded:
                    out.append(ch)
                    spans.append((m.start(), m.end()))
                i = m.end()
                continue
        m = TAG.match(raw, i) if raw[i] == "<" else None
        if m:
            i = m.end()
            continue
        ch = raw[i]
        if invisible(ch):
            i += 1
            continue
        folded = unicodedata.normalize("NFKC", ch)
        folded = "".join(c for c in unicodedata.normalize("NFKD", folded) if unicodedata.category(c) != "Mn")
        folded = "".join(SMALL_CAPS.get(c, c) for c in folded)
        for c in folded or "":
            out.append(c)
            spans.append((i, i + 1))
        i += 1
    text = "".join(out)
    # Lookalikes: only inside words that also contain Latin letters.
    chars = list(text)
    for m in re.finditer(r"[^\W\d_]+", text):
        word = m.group(0)
        if re.search(r"[A-Za-z]", word) and any(c in CONFUSABLE for c in word):
            for k in range(m.start(), m.end()):
                chars[k] = CONFUSABLE.get(chars[k], chars[k])
    return "".join(chars), spans


def _decode(seq):
    """%66%75 or \\x62\\x61 or \\u0062 -> text, only if the result is plain printable text."""
    try:
        if seq.startswith("%"):
            text = bytes.fromhex(seq.replace("%", "")).decode("utf-8")
        elif seq.startswith("\\x"):
            text = bytes.fromhex(seq.replace("\\x", "")).decode("utf-8")
        else:
            text = "".join(chr(int(h, 16)) for h in re.findall(r"\\u([0-9A-Fa-f]{4})", seq))
    except (ValueError, UnicodeDecodeError):
        return None
    return text if text and all(c.isprintable() and not c.isspace() for c in text) else None


def normalize(raw):
    return normalize_with_map(raw)[0]


def to_raw(spans, s, e):
    """Map a normalized span back to the original text."""
    if spans is None:
        return s, e
    if s >= len(spans):
        end = spans[-1][1] if spans else 0
        return end, end
    rs, re_ = spans[s][0], spans[max(s, e - 1)][1]
    return rs, re_


def widen_over_tags(raw, s, e):
    """If a span cuts through HTML tags ("bas</b><i>tard"), take the surrounding tags with it so the
    replacement doesn't leave them unbalanced."""
    if "<" not in raw[s:e]:
        return s, e
    before = re.search(r"(?:<[^<>]{1,80}>)+$", raw[:s])
    after = re.match(r"(?:<[^<>]{1,80}>)+", raw[e:])
    return (before.start() if before else s), (e + after.end() if after else e)


def to_norm(spans, s, e):
    """Map an original span to the normalized text (for spans known in the original, like seeds)."""
    if spans is None:
        return s, e
    ns = next((k for k, (a, b) in enumerate(spans) if b > s), len(spans))
    ne = next((k for k, (a, b) in enumerate(spans) if a >= e), len(spans))
    return ns, max(ns, ne)


def strip_invisible(text):
    """Remove invisible characters from output: they can carry a hidden fingerprint of the writer.
    A zero-width joiner between two emoji is kept, since it builds a single emoji."""
    out = []
    for k, ch in enumerate(text):
        if not invisible(ch):
            out.append(ch)
        elif ch == "‍" and 0 < k < len(text) - 1 and EMOJI.match(text[k - 1]) and EMOJI.match(text[k + 1]):
            out.append(ch)
    return "".join(out)
