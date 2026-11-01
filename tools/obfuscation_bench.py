"""Adversarial obfuscation benchmark: is a value still caught after it has been disguised?

    .venv/bin/python tools/obfuscation_bench.py            # rules only (fast, no model)
    .venv/bin/python tools/obfuscation_bench.py --model    # with the trained model

For each target (profanity and personal data) and each technique, the disguised value is placed in
a sentence and run through the full pipeline. Caught = the disguised value is gone from the output (and in "You're a ..." sentences, "You're" is
kept: the model must not rename the reader as a person).
A separate clean set checks the other side: lookalike-but-innocent text must come back unchanged.
"""

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from redact.pipeline import clean  # noqa: E402

BOLD = {c: chr(0x1D41A + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
BOLD.update({c: chr(0x1D400 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")})
BOLD.update({c: chr(0x1D7CE + i) for i, c in enumerate("0123456789")})
ITALIC = {c: chr(0x1D44E + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
ITALIC["h"] = "ℎ"
SANS = {c: chr(0x1D5EE + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
MONO = {c: chr(0x1D68A + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
MONO.update({c: chr(0x1D7F6 + i) for i, c in enumerate("0123456789")})
FULL = {chr(c): chr(c + 0xFEE0) for c in range(0x21, 0x7F)}
CIRCLED = {c: chr(0x24D0 + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
SMALLCAP = dict(zip("abcdefghijklmnoprstuvwyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ"))
CYR = {"a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у", "i": "і"}
LEET = {"a": "4", "e": "3", "i": "1", "o": "0", "s": "$", "t": "7"}


def mapc(table):
    return lambda w: "".join(table.get(c, c) for c in w)


def every_other(table):
    return lambda w: "".join(table.get(c, c) if k % 2 == 0 else c for k, c in enumerate(w))


def inside(sep):
    return lambda w: w[: len(w) // 2] + sep + w[len(w) // 2:]


TECHNIQUES = {
    "plain": lambda w: w,
    "math bold": mapc(BOLD),
    "math italic": mapc(ITALIC),
    "sans bold": mapc(SANS),
    "monospace": mapc(MONO),
    "fullwidth": mapc(FULL),
    "circled": mapc(CIRCLED),
    "small caps": mapc(SMALLCAP),
    "cyrillic lookalikes": mapc(CYR),
    "zero-width space": inside("​"),
    "zero-width joiner": inside("‍"),
    "soft hyphen": inside("­"),
    "word joiner": inside("⁠"),
    "html entity": lambda w: f"&#{ord(w[0])};" + w[1:],
    "html tag": lambda w: w[:2] + "<b>" + w[2:4] + "</b>" + w[4:],
    "diacritics": lambda w: "".join(c + "́" if c in "aeiou" else c for c in w),
    "mixed case": lambda w: "".join(c.upper() if k % 2 else c for k, c in enumerate(w)),
}
WORD_ONLY = {
    "leetspeak": every_other(LEET),
    "asterisk mask": lambda w: w[0] + "*" * (len(w) - 2) + w[-1] if len(w) > 5 else w[0] + "*" + w[2:],
    "dots between letters": lambda w: ".".join(w),
    "spaces between letters": lambda w: " ".join(w),
    "repeated letters": lambda w: "".join(c * 3 if c in "aeiou" else c for c in w),
    "symbol for letter": lambda w: w.replace("o", "@", 1) if "o" in w else w.replace("u", "#", 1),
    "newline inside": lambda w: w[: len(w) // 2] + "\n" + w[len(w) // 2:],
    "tab inside": lambda w: w[: len(w) // 2] + "\t" + w[len(w) // 2:],
    "punctuation runs": lambda w: w[:2] + "..." + w[2:4] + "..." + w[4:],
    "dash mask": lambda w: w[0] + "-" * (len(w) - 1),
    "url encoding": lambda w: "".join(f"%{ord(c):02X}" for c in w),
    "hex escapes": lambda w: "".join(f"\\x{ord(c):02x}" for c in w),
    "html tags split": lambda w: f"<b>{w[:3]}</b><i>{w[3:]}</i>",
    "fullwidth + leet + zero-width": lambda w: "".join(FULL.get(c, c) for c in w[:2]) + "\u200b" + every_other(LEET)(w[2:]),
    "math bold + cyrillic": lambda w: "".join(BOLD.get(c, c) for c in w[:3]) + mapc(CYR)(w[3:]),
}
PROFANITY = ["motherfucker", "fucking", "bullshit", "asshole", "bitch", "putangina", "gago", "cunt", "whore",
             "douchebag", "wanker", "kingina", "pakshet", "tarantado"]
PII = {"email": "ana.reyes@corp.example.com", "phone": "0917 555 0142", "card": "4111 1111 1111 1111",
       "password": "Winter2026!"}
SENTENCE = {"profanity": "Honestly that {} keeps changing our schedule.",
            "email": "Please email me at {} about the schedule.", "phone": "Please call me at {} about the schedule.",
            "card": "My card number is {} for the refund.", "password": "The server password: {} was shared in chat."}
CLEAN = [
    "The café near the naïve résumé desk serves crème brûlée on Fridays.", "AT&T and R&D shared a Q&A session at 3pm.",
    "The formula is x² + 2x and costs ½ of the budget.", "Привет, как дела? Καλημέρα σε όλους.",
    "👨‍👩‍👧 family photo from the outing.", "Please assess the class schedule and the cocktail budget.",
    "Shiitake mushrooms again in the canteen.", "I did kung fu and got a BS degree, damn it, what the hell.",
    "The list items were a b c d and then e.", "Our reputation and computation are fine, said the deputy.",
    "Ｗｅ ｗｏｎ the regional award this year.", "The 𝐐𝟑 report is finally done.",
    "Please send the report\nby Friday so we can go\nhome early.", "Items:\n- shift swap\n- bus pass\n- gas allowance",
    "We hit 50% of target, see C:\\xfiles and 100%25 complete.", "Use the <b>bold</b> button to save.",
    "Moby Dick is a classic novel about a whale.", "The cock crowed at 5am near the farm.",
    "Our office cat is a fluffy pussy cat.", "It hurt like a pin prick.",
    "Leche flan sa canteen, hayop ka sa sarap.", "Scunthorpe and Essex offices, a cocktail and a class assessment.",
]


def none_model(text, max_tokens=None):
    return '{"edits": []}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="store_true", help="use the trained model instead of rules only")
    a = ap.parse_args()
    model = none_model
    if a.model:
        from run_model import Qwen
        model = Qwen(str(Path(__file__).resolve().parent.parent / "adapters_best"))
    rates = defaultdict(lambda: [0, 0])
    misses = []
    for tech, fn in {**TECHNIQUES, **WORD_ONLY}.items():
        for w in PROFANITY:
            dis = fn(w)
            for template in (SENTENCE["profanity"], "You're a {}."):
                out = clean(model, template.format(dis)).text
                ok = dis not in out and w not in out and not ("You're" in template and "You're" not in out)
                rates[tech][0] += ok
                rates[tech][1] += 1
                if not ok:
                    misses.append((tech, dis, out))
        if tech in WORD_ONLY:
            continue
        for kind, value in PII.items():
            dis = fn(value)
            out = clean(model, SENTENCE[kind].format(dis)).text
            ok = dis not in out and value not in out
            rates[tech][0] += ok
            rates[tech][1] += 1
            if not ok:
                misses.append((tech, dis, out))
    print(f"{'technique':24} caught")
    total = [0, 0]
    for tech, (ok, n) in rates.items():
        print(f"{tech:24} {ok}/{n}")
        total[0] += ok
        total[1] += n
    print(f"{'TOTAL':24} {total[0]}/{total[1]} ({100 * total[0] / total[1]:.1f}%)")
    changed = [(c, clean(model, c).text) for c in CLEAN]
    bad = [(c, o) for c, o in changed if o != c]
    print(f"\nclean lookalike text left unchanged: {len(CLEAN) - len(bad)}/{len(CLEAN)}")
    for tech, dis, out in misses[:15]:
        print(f"  MISSED [{tech}] {dis!r} -> {out!r}")
    for c, o in bad:
        print(f"  CHANGED clean text: {c!r} -> {o!r}")
    return 0 if not misses and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
