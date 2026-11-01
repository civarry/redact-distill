"""Profanity detection that survives disguise: joined words, masking, leetspeak, stretched letters,
and Filipino profanity.

Each word is normalized before matching:
    lowercase, leetspeak undone (1/! -> i, @/4 -> a, $/5 -> s, 3 -> e, 0 -> o, 7 -> t),
    separators inside the word dropped (f-ck, f.u.c.k), repeated letters collapsed (fuuuck -> fuck),
    and * treated as missing letters (f*ck, bulls**t, a**hole).
then matched against roots, including inside compounds (motherfucker, clusterfuck, dipshit).

Strong profanity only. Mild words that carry the writer's opinion stay (damn, hell, crap, sucks,
idiot, stupid, bwisit, leche, bobo, pucha, lintik), as GUIDELINES.md says. Words that also have an
ordinary meaning are left out on purpose ("fu" in kung fu, "bs" in BS degree, "gaga"). Ordinary words that contain the same letters
are protected (shiitake, assess, class, reputation, Scunthorpe).

Replacements keep the sentence readable without adding opinion:
    intensifiers and interjections are deleted  ("f*cking useless" -> "useless")
    insult nouns become "jerk"                  ("such an a**hole" -> "such a jerk")
    shit/bullshit as a noun becomes "nonsense"  ("Stop the bulls**t" -> "Stop the nonsense")
    clusterfuck becomes "mess", shitty becomes "bad"
"""

import re

# @ and symbols stand for an unknown letter (m@ther, #uck), matched as a wildcard below.
LEET = str.maketrans({"1": "i", "!": "i", "|": "i", "4": "a", "$": "s", "5": "s", "3": "e", "0": "o", "7": "t",
                      "+": "t", "v": "u", "@": "*", "#": "*", "%": "*", "^": "*", "&": "*", "?": "*"})
TOKEN = re.compile(r"[A-Za-z0-9*@$!|+#%^&](?:[A-Za-z0-9*@$!|+#%^&?.\-_']*[A-Za-z0-9*@$|+#%^&])?")
PROTECTED = re.compile(r"^(?:shi+ta+ke|shitake|mushroom\w*|matsushita|scunthorpe|assess\w*|class\w*|pass\w*|mass\w*|bass\w*|"
                       r"grass\w*|glass\w*|brass\w*|compass\w*|embarrass\w*|harass\w*|cocktail\w*|hancock|"
                       r"dickens|dickinson|reputa\w*|computa\w*|disputa\w*|amputa\w*|deputa\w*|imputa\w*|"
                       r"titan\w*|therapist\w*|analys\w*|sussex|essex|middlesex)$")

# (compiled pattern on the normalized word, kind)
ROOTS = [
    (re.compile(r"^(?:mother|motha)?f(?:u|a|o)?(?:c?k|q|kk)(?:ing|in|n|kin|kn)$|^f(?:k|c)(?:ing|in|n)$|^ph(?:u|a)(?:c?k)(?:ing|in)$"
                r"|^(?:ef+|eff)(?:ing|in)$|^motherf\w*ing$|^fing$"), "intensifier"),   # fing: "f-ing" with the dash dropped
    (re.compile(r"^(?:mother|motha|mutha|muther|muda|mudda|moda|muta)f(?:u|a)?c?k(?:er|a|ah|as|ers|kers|uh)?s?$"), "insult"),
    (re.compile(r"^clusterf(?:u|a)?c?k$"), "mess"),
    (re.compile(r"^f(?:u|a|o)?c?k(?:ed|d)?(?:\s*up)?$|^f(?:u|o)?q$|^ph(?:u|a)c?k$|^fk$|^fuk$"), "interjection"),
    (re.compile(r"^(?:bul+|horse)?shi?t(?:ty|e|z)?s?$|^(?:bul+|horse)?sh(?:i|y)t$"), "shit"),
    (re.compile(r"^fu?ck(?:er|a|ah)s?$|^fker$|^dipshi?t(?:s)?$|^shi?thead(?:s)?$|^dickhead(?:s)?$|^jackas+(?:es)?$|^dumb?as+$|^as+h(?:o|0)le?s?$|"
                r"^as+wipe$|^bastard(?:s)?$|^bi(?:a|y)?tch(?:es|y)?$|^bych$|^twat(?:s)?$|^wanker(?:s)?$|^prick(?:s)?$"),
     "insult"),
    (re.compile(r"^(?:wtf|stfu|gtfo)$"), "interjection"),
    # Filipino
    (re.compile(r"^(?:puta(?:ng)?|p(?:u|o)tang?ina(?:ng|mo)?|tang?ina(?:ng|mo)?|punyeta|pakyu)$"), "interjection"),
    (re.compile(r"^(?:gago|ulol|olol|tarantado|tarantada|kupal|hinayupak)$"), "insult"),
]
NOUN_BEFORE = re.compile(r"(?i)\b(?:a|an|the|you|such\s+a|such\s+an|this|that|what\s+a|what\s+an|total|complete|"
                         r"absolute|real|fucking|ang|si|mga|ng|kayong|ikaw\s+na)\s*$")
SHIT_NOUN_BEFORE = re.compile(r"(?i)\b(?:is|was|the|this|that|such|of|total|complete|absolute|pure|more|same|no|"
                              r"this\s+is|it'?s)\s*$")


def normalize(word):
    w = word.lower().translate(LEET)
    w = re.sub(r"(?<=\w)[.\-_'](?=\w)", "", w)       # f-ck, f.u.c.k
    w = re.sub(r"([a-z])\1+", r"\1", w)              # fuuuck -> fuck, asshole -> ashole
    return w


def _matches(norm):
    """(kind) for a normalized word, or None. * stands for one to three missing letters."""
    if "*" in norm:
        candidates = ["fucking", "fuckin", "fucker", "fuck", "fucked", "shit", "shity", "bulshit", "bullshit", "bitch", "biches",
                      "ashole", "asholes", "motherfucker", "dick", "dickhead", "bastard", "puta", "putangina", "gago"]
        # A run of k stars hides about k letters ("m**********r" hides ten): allow k-1 to k+1.
        body = re.escape(norm).replace(r"\*", "*")
        pat = re.compile("^" + re.sub(r"\*+", lambda m: f"[a-z]{{{max(1, len(m.group(0)) - 1)},{len(m.group(0)) + 2}}}", body) + "$")
        for c in candidates:
            if pat.match(c):
                return _matches(c)
        return None
    for pat, kind in ROOTS:
        if pat.match(norm):
            return kind
    if re.search(r"(?:moth|muth|mud|mot)(?:er|a|ah)f", norm):
        return "insult"
    if len(norm) >= 8:                       # one letter off a long word: motherfucer, putagina
        for cand, kind in LONG_WORDS:
            if abs(len(cand) - len(norm)) <= 1 and _within_one(norm, cand):
                return kind
    return None


LONG_WORDS = [("motherfucker", "insult"), ("motherfucking", "intensifier"), ("clusterfuck", "mess"),
              ("putangina", "interjection"), ("tarantado", "insult"), ("bulshit", "shit")]


def _within_one(a, b):
    """True if a and b differ by at most one insertion, deletion or substitution."""
    if a == b:
        return True
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        diff += 1
        if diff > 1:
            return False
        if len(a) == len(b):
            i += 1
        j += 1
    return diff + (len(b) - j) + (len(a) - i) <= 1


def _case(original, replacement):
    if original.isupper() and len(original) > 1:
        return replacement.upper()
    return replacement


SPACED = re.compile(r"(?<![A-Za-z])(?:[A-Za-z*@$!][ .\-_]){3,}[A-Za-z*@$!](?![A-Za-z])")
SPLIT_FIRST = {"mother", "motha", "mutha", "muther", "bul", "bull", "dip", "cluster", "horse", "as", "ass", "tang",
               "putang", "puta", "jack", "dick", "shit"}


def _hit(raw, s, e, word, kind):
    before = raw[max(0, s - 25):s]
    norm = normalize(word.replace(" ", ""))
    if kind == "insult":
        if NOUN_BEFORE.search(before):
            plural = norm.endswith("s") and not norm.endswith("ss")
            to = "jerks" if plural else "jerk"
            art = re.search(r"(?i)\ban\s+$", before)
            if art:
                s, to = s - len(art.group(0)), ("a " + to if raw[s - len(art.group(0))].islower() else "A " + to)
        else:
            to = ""
    elif kind == "shit":
        to = "bad" if norm.startswith(("shity", "shitty")) else ("nonsense" if SHIT_NOUN_BEFORE.search(before) else "")
    elif kind == "mess":
        to = "mess"
    else:
        to = ""
    if to == "" and raw[e:e + 1] == "," and (s == 0 or re.search(r"[.!?\n]\s*$", raw[:s])):
        e += 1
    the = re.search(r"(?i)\bthe\s+$", before)
    if to == "" and kind == "interjection" and the:      # "what the f u c k" -> "what"
        s -= len(the.group(0))
    return (s, e, {"kind": "curse", "from": raw[s:e], "to": _case(word, to)})


def detect(raw):
    """(start, end, edit) for each profanity found."""
    hits, taken = [], []

    def free(s, e):
        return not any(s < b and a < e for a, b in taken)

    for m in SPACED.finditer(raw):           # "f u c k i n g", "s.h.i.t"
        joined = re.sub(r"[ .\-_]", "", m.group(0))
        kind = _matches(normalize(joined))
        if kind:
            hits.append(_hit(raw, m.start(), m.end(), joined, kind))
            taken.append((m.start(), m.end()))
    toks = list(TOKEN.finditer(raw))
    for a, b in zip(toks, toks[1:]):         # "mother fucker", "bull shit", "tang ina"
        gap = raw[a.end():b.start()]
        if gap not in (" ", "-") or normalize(a.group(0)) not in SPLIT_FIRST or not free(a.start(), b.end()):
            continue
        joined = a.group(0) + b.group(0)
        kind = _matches(normalize(joined)) or (_matches("tangina") if normalize(joined) in ("tangina", "putangina") else None)
        if kind:
            hits.append(_hit(raw, a.start(), b.end(), joined, kind))
            taken.append((a.start(), b.end()))
    for m in TOKEN.finditer(raw):
        if not free(m.start(), m.end()):
            continue
        word = m.group(0)
        if not re.search(r"[A-Za-z]", word):
            continue
        norm = normalize(word)
        if PROTECTED.match(norm) or PROTECTED.match(word.lower()):
            continue
        kind = _matches(norm)
        if not kind:
            continue
        hits.append(_hit(raw, m.start(), m.end(), word, kind))
    return hits
