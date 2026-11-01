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
                r"^as+wipe$|^bastard(?:s)?$|^bi(?:a|y)?tch(?:es|y)?$|^bych$|^twat(?:s)?$|^wanker(?:s)?$"),
     "insult"),
    (re.compile(r"^(?:wtf|stfu|gtfo)$"), "interjection"),
    # Filipino
    (re.compile(r"^(?:puta(?:ng)?|p(?:u|o)tang?ina(?:ng|mo)?|tang?ina(?:ng|mo)?|punyeta|pakyu)$"), "interjection"),
    (re.compile(r"^(?:gago|ulol|olol|tarantado|tarantada|kupal|hinayupak)$"), "insult"),
]

# Every word here is matched in every disguise (fonts, masks, leetspeak, spacing...). Keys are
# normalized forms: lowercase, double letters collapsed (pussy -> pusy, jackass -> jackas).
WORDS = {
    # English insults (become "jerk" after an article: "such a jerk")
    "cunt": "insult", "cunts": "insult", "whore": "insult", "whores": "insult", "slut": "insult", "sluts": "insult",
    "douche": "insult", "douchebag": "insult", "douchebags": "insult", "arsehole": "insult", "arseholes": "insult",
    "jackas": "insult", "dumbas": "insult", "wanker": "insult", "twat": "insult", "sonofabitch": "insult",
    "motherfucker": "insult", "bastard": "insult", "bitch": "insult", "ashole": "insult", "dickhead": "insult",
    # English nonsense-nouns (become "nonsense" where a noun fits)
    "bolocks": "shit", "bulshit": "shit", "horseshit": "shit",
    # Filipino (deleted; insults become "jerk" after an article)
    "kingina": "interjection", "kinginamo": "interjection", "inamo": "interjection", "tangnamo": "interjection",
    "tangna": "interjection", "pakshet": "interjection", "pakingshet": "interjection", "punyemas": "interjection",
    "bwakanangina": "interjection", "bwakananginamo": "interjection", "anakngputa": "insult", "putangina": "interjection",
    "tangina": "interjection", "punyeta": "interjection", "pakyu": "interjection", "gago": "insult", "ulol": "insult",
    "tarantado": "insult", "kupal": "insult", "hinayupak": "insult",
}
# Words that are profanity only as an insult ("you dick", "such a prick"); otherwise a name, an
# animal or an ordinary word (Dick Smith, a cock crowing, the cat, a pinprick).
CONTEXT_WORDS = {"dick", "dicks", "cock", "cocks", "pusy", "pusies", "prick", "pricks"}
MULTI = [  # multi-word forms joined before matching
    (re.compile(r"(?i)\bpiss\s+off\b"), "interjection"),
    (re.compile(r"(?i)\bson\s+of\s+an?\s+(?=\S)"), None),   # handled by the insult rule ("son of a bitch")
    (re.compile(r"(?i)\banak\s+ng\s+puta\b"), "insult"),
    (re.compile(r"(?i)\btang\s+ina\s+mo\b|\bina\s+mo\b"), "interjection"),
]
# Stronger than NOUN_BEFORE: what must come before dick/cock/pussy/prick for them to be insults.
INSULT_BEFORE = re.compile(r"(?i)(?:\byou(?:'re|\s+are)?(?:\s+such)?(?:\s+an?)?|\bsuch\s+an?|\bwhat\s+an?|"
                           r"\b(?:is|was|being|be|are|'s)\s+(?:such\s+)?an?|\ban?\s+(?:total|complete|real|absolute|"
                           r"fucking|massive|huge|little|stupid))\s+(?:(?:total|complete|real|absolute|little|stupid|"
                           r"fucking|massive|huge|big)\s+)?$")
NOUN_BEFORE = re.compile(r"(?i)\b(?:a|an|the|you|such\s+a|such\s+an|this|that|what\s+a|what\s+an|total|complete|"
                         r"absolute|real|fucking|ang|si|mga|ng|kayong|ikaw\s+na)\s*$")
SHIT_NOUN_BEFORE = re.compile(r"(?i)\b(?:is|was|the|this|that|such|of|total|complete|absolute|pure|more|same|no|"
                              r"this\s+is|it'?s)\s*$")


def normalize(word):
    w = word.lower().translate(LEET)
    w = re.sub(r"(?<=[\w*])[.\-_'·•~…]+(?=[\w*])", "", w)   # f-ck, f.u.c.k, mo...ther
    w = re.sub(r"([a-z])\1+", r"\1", w)              # fuuuck -> fuck, asshole -> ashole
    return w


def _matches(norm, strict=False):
    """(kind) for a normalized word, or None. * stands for missing letters. strict skips the loose
    "contains motherf" fallback, for words assembled from several pieces."""
    if "*" in norm:
        candidates = ["fucking", "fuckin", "fucker", "fuck", "fucked", "shit", "shity", "bullshit", "biches",
                      "asholes"] + list(WORDS) + sorted(CONTEXT_WORDS)
        # A run of k stars hides about k letters ("m**********r" hides ten): allow k-1 to k+1.
        body = re.escape(norm).replace(r"\*", "*")
        # A long run may also hide spaces ("s************h" for "son of a bitch"), so it can stand
        # for fewer letters than it has stars.
        pat = re.compile("^" + re.sub(r"\*+", lambda m: f"[a-z]{{{max(1, len(m.group(0)) - len(m.group(0)) // 4 - 1)},"
                                                          f"{len(m.group(0)) + 2}}}", body) + "$")
        for c in sorted(candidates, key=lambda c: abs(len(c) - len(norm))):   # f*** -> fuck, not fucking
            if pat.match(c):
                return _matches(c)
        return None
    if norm in WORDS:
        return WORDS[norm]
    if norm in CONTEXT_WORDS:
        return "context"
    for pat, kind in ROOTS:
        if pat.match(norm):
            return kind
    if not strict and re.search(r"(?:moth|muth|mud|mot)(?:er|a|ah)f", norm):
        return "insult"
    if len(norm) >= 8 and not strict:        # one letter off a long word: motherfucer, putagina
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
JOIN_GAP = re.compile(r"[ \t\n\r.…·•_~*-]{1,4}")
MASKED = re.compile(r"(?<![\w*])[A-Za-z]{1,4}(?:[-_]{2,}[A-Za-z]{0,4})+(?![\w*])")
SPLIT_FIRST = {"mother", "motha", "mutha", "muther", "bul", "bull", "dip", "cluster", "horse", "as", "ass", "tang",
               "putang", "puta", "jack", "dick", "shit"}


def _hit(raw, s, e, word, kind):
    before = re.sub(r"(?<=\w)[.\-_](?=\w)", "", raw[max(0, s - 25):s])     # "Y.o.u " reads as "You "
    if kind == "context":
        if not INSULT_BEFORE.search(before):
            return None                      # "Dick Smith", "the cock crowed", "a pin prick": not an insult
        kind = "insult"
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
    son = re.search(r"(?i)\bson\s+of\s+an?\s+$", before)
    if son and kind == "insult" and to:                     # "son of a bitch" is one insult
        s, to = s - len(son.group(0)), _case(word, "jerk")
    the = re.search(r"(?i)\bthe\s+$", before)
    if to == "" and kind == "interjection" and the:      # "what the f u c k" -> "what"
        s -= len(the.group(0))
    return (s, e, {"kind": "curse", "from": raw[s:e], "to": _case(word, to)})


def _add(hits, taken, hit):
    if hit is not None:
        hits.append(hit)
        taken.append((hit[0], hit[1]))


def detect(raw):
    """(start, end, edit) for each profanity found."""
    hits, taken = [], []
    for pat, kind in MULTI:                  # "piss off", "anak ng puta", "ina mo"
        if kind is None:
            continue
        for m in pat.finditer(raw):
            _add(hits, taken, _hit(raw, m.start(), m.end(), m.group(0), kind))

    def free(s, e):
        return not any(s < b and a < e for a, b in taken)

    for m in SPACED.finditer(raw):           # "f u c k i n g", "s.h.i.t", "Y.o.u a.s.s.h.o.l.e"
        letters = list(re.finditer(r"[^ .\-_]", m.group(0)))
        found = None
        for lead in range(0, min(3, len(letters) - 3)):          # "a f u c k": the article isn't part of it
            for trail in range(0, min(2, len(letters) - lead - 3)):
                part = letters[lead:len(letters) - trail]
                kind = _matches(normalize("".join(x.group(0) for x in part)))
                if kind:
                    found = (m.start() + part[0].start(), m.start() + part[-1].end(), kind)
                    break
            if found:
                break
        if found:
            s0, e0, kind = found
            _add(hits, taken, _hit(raw, s0, e0, raw[s0:e0], kind))
            continue
        for part in re.finditer(r"\S+", m.group(0)):       # each space-separated piece on its own
            pk = _matches(normalize(re.sub(r"[.\-_]", "", part.group(0))))
            ps, pe = m.start() + part.start(), m.start() + part.end()
            if pk and free(ps, pe):
                _add(hits, taken, _hit(raw, ps, pe, part.group(0), pk))
    for m in MASKED.finditer(raw):           # "f---", "sh--", "b----h"
        if free(m.start(), m.end()):
            kind = _matches(re.sub(r"[-_]", "*", m.group(0).lower()))
            if kind:
                _add(hits, taken, _hit(raw, m.start(), m.end(), m.group(0), kind))
    toks = list(TOKEN.finditer(raw))
    for k in range(len(toks)):               # "mother fucker", "moth⏎erfucker", "mother⇥fucker", "bull shit"
        for size in (3, 2):
            group = toks[k:k + size]
            if len(group) < size or not free(group[0].start(), group[-1].end()):
                continue
            gaps = [raw[x.end():y.start()] for x, y in zip(group, group[1:])]
            if not all(JOIN_GAP.fullmatch(g) for g in gaps):
                continue
            first = normalize(group[0].group(0))
            pieces_match = [bool(_matches(normalize(x.group(0)))) for x in group]
            if any(pieces_match) and not (size == 2 and first in SPLIT_FIRST):
                continue                    # a whole word is already profanity: not a disguised split
            joined = "".join(x.group(0) for x in group)
            kind = _matches(normalize(joined), strict=True)
            deliberate = any(re.search(r"[\n\t]", g) for g in gaps)   # a line break or tab mid-word
            if kind and (first in SPLIT_FIRST or len(normalize(joined)) >= 8 or (deliberate and len(normalize(joined)) >= 4)):
                _add(hits, taken, _hit(raw, group[0].start(), group[-1].end(), joined, kind))
                break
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
        _add(hits, taken, _hit(raw, m.start(), m.end(), word, kind))
    return hits
