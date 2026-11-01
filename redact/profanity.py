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

LEET = str.maketrans({"1": "i", "!": "i", "|": "i", "@": "a", "4": "a", "$": "s", "5": "s", "3": "e",
                      "0": "o", "7": "t", "+": "t"})
TOKEN = re.compile(r"[A-Za-z0-9*@$!|+](?:[A-Za-z0-9*@$!|+.\-_']*[A-Za-z0-9*@$|+])?")
PROTECTED = re.compile(r"^(?:shi+ta+ke|shitake|mushroom\w*|matsushita|scunthorpe|assess\w*|class\w*|pass\w*|mass\w*|bass\w*|"
                       r"grass\w*|glass\w*|brass\w*|compass\w*|embarrass\w*|harass\w*|cocktail\w*|hancock|"
                       r"dickens|dickinson|reputa\w*|computa\w*|disputa\w*|amputa\w*|deputa\w*|imputa\w*|"
                       r"titan\w*|therapist\w*|analys\w*|sussex|essex|middlesex)$")

# (compiled pattern on the normalized word, kind)
ROOTS = [
    (re.compile(r"^(?:mother|motha)?f(?:u|a|o)?(?:c?k|q|kk)(?:ing|in|n|kin|kn)$|^f(?:k|c)(?:ing|in|n)$|^ph(?:u|a)(?:c?k)(?:ing|in)$"
                r"|^(?:ef+|eff)(?:ing|in)$|^motherf\w*ing$|^fing$"), "intensifier"),   # fing: "f-ing" with the dash dropped
    (re.compile(r"^(?:mother|motha)f(?:u|a)?c?k(?:er|a|ah|as|ers|kers)?s?$"), "insult"),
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
        candidates = ["fucking", "fuckin", "fucker", "fuck", "fucked", "shit", "shity", "bulshit", "bitch", "biches",
                      "ashole", "asholes", "motherfucker", "dick", "dickhead", "bastard", "puta", "putangina", "gago"]
        pat = re.compile("^" + re.sub(r"\*+", "[a-z]{1,3}", re.escape(norm).replace(r"\*", "*")) + "$")
        for c in candidates:
            if pat.match(c):
                return _matches(c)
        return None
    for pat, kind in ROOTS:
        if pat.match(norm):
            return kind
    if re.search(r"motherf", norm):
        return "insult"
    return None


def _case(original, replacement):
    if original.isupper() and len(original) > 1:
        return replacement.upper()
    return replacement


def detect(raw):
    """(start, end, edit) for each profanity found."""
    hits = []
    for m in TOKEN.finditer(raw):
        word = m.group(0)
        if not re.search(r"[A-Za-z]", word):
            continue
        norm = normalize(word)
        if PROTECTED.match(norm) or PROTECTED.match(word.lower()):
            continue
        kind = _matches(norm)
        if not kind:
            continue
        s, e = m.start(), m.end()
        before = raw[max(0, s - 25):s]
        if kind == "insult":
            if NOUN_BEFORE.search(before):
                plural = norm.endswith("s") and not norm.endswith("ss")
                to = "jerks" if plural else "jerk"
                art = re.search(r"(?i)\ban\s+$", before)
                if art:                               # "an a**hole" -> "a jerk"
                    s, to = s - len(art.group(0)), ("a " + to if raw[s - len(art.group(0))].islower() else "A " + to)
            else:
                to = ""
        elif kind == "shit":
            if norm.startswith(("shity", "shitty")):
                to = "bad"
            elif SHIT_NOUN_BEFORE.search(before):
                to = "nonsense"
            else:
                to = ""
        elif kind == "mess":
            to = "mess"
        else:
            to = ""
        # An interjection that opens a sentence takes its comma with it: "Putangina, late na" -> "late na"
        if to == "" and raw[e:e + 1] == "," and (s == 0 or re.search(r"[.!?\n]\s*$", raw[:s])):
            e += 1
        hits.append((s, e, {"kind": "curse", "from": raw[s:e], "to": _case(word, to)}))
    return hits
