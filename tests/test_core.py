"""Checks for markup, edit application and the rules. Run: python -m tests.test_core"""
from redact.core import parse, apply, problems, merge_contacts, EditError

def check(cond, msg):
    assert cond, msg

m = "My manager [[name:John|]] yelled at me again in front of the whole [[place:Cebu|]] team, this is [[curse:fucking|]] ridiculous"
raw, edits = parse(m)
check(raw == "My manager John yelled at me again in front of the whole Cebu team, this is fucking ridiculous", raw)
out = apply(raw, edits)
check(out == "My manager yelled at me again in front of the whole team, this is ridiculous", out)

# deletion at the start, and before punctuation
raw, edits = parse("[[curse:WTF|]] is this schedule. Ask [[name:Ana|]].")
check(apply(raw, edits) == "is this schedule. Ask.", apply(raw, edits))

# word boundaries: "Ana" must not match inside "Banana", and repeats are per occurrence
raw = "Banana bread, then Ana left. Ana again."
eds = [{"kind": "name", "from": "Ana", "to": "my lead"}, {"kind": "name", "from": "Ana", "to": "she"}]
check(apply(raw, eds) == "Banana bread, then my lead left. she again.", apply(raw, eds))

# case-sensitive: the verb "mark" is not the name "Mark"
raw = "Please mark the box. Mark ignored it."
check(apply(raw, [{"kind": "name", "from": "Mark", "to": "My lead"}]) == "Please mark the box. My lead ignored it.", "mark")

# rule checks catch smuggling and made-up swaps
check(problems("Ana said", [{"kind": "name", "from": "Ana", "to": "Ana's boss"}]), "smuggle")
check(problems("this is shit", [{"kind": "curse", "from": "shit", "to": "awful stuff"}]), "swap")
check(problems("hi", [{"kind": "name", "from": "Bob", "to": ""}]), "missing")
check(not problems(raw, [{"kind": "name", "from": "Mark", "to": "My lead"}]), "valid")

# untouched text stays byte-identical, typos and spacing included
raw, edits = parse("teh  scheduel is ,bad and [[name:Rick|my sup]] dont care")
check(apply(raw, edits) == "teh  scheduel is ,bad and my sup dont care", apply(raw, edits))

# regex net adds missed contacts in order
raw = "call me 0917 123 4567 or mail ana.r@corp.com, Ana"
eds = merge_contacts(raw, [{"kind": "name", "from": "Ana", "to": "me"}])
check([e["to"] for e in eds] == ["[phone removed]", "[email removed]", "me"], eds)

try:
    parse("bad [[name:x]] mark"); check(False, "malformed accepted")
except EditError:
    pass
print("all core checks pass")

from redact.core import usable
raw = "Ana and Ben argued. Ana left."
eds = [{"kind": "name", "from": "Ana", "to": "a coworker"}, {"kind": "name", "from": "Zed", "to": ""},
       {"kind": "curse", "from": "argued", "to": "fought hard"}, {"kind": "name", "from": "Ana", "to": "she"}]
check([e["from"] for e in usable(raw, eds)] == ["Ana", "Ana"], usable(raw, eds))
print("usable checks pass")

raw, edits = parse("text me [[contact:0917 555 0142|[phone removed]]] ok")
check(apply(raw, edits) == "text me [phone removed] ok" and raw == "text me 0917 555 0142 ok", apply(raw, edits))
print("contact markup checks pass")

check(not problems("Ana said", [{"kind": "name", "from": "Ana", "to": "our CEO"}]), "acronym allowed")
check(not problems("ANA SAID", [{"kind": "name", "from": "ANA", "to": "MY SUPERVISOR"}]), "caps allowed")
check(problems("Ana said", [{"kind": "name", "from": "Ana", "to": "our Bob"}]), "new name blocked")
print("capitalization rule checks pass")

check(not problems("After 7 years here", [{"kind": "detail", "from": "After 7 years here", "to": "After many years here"}]), "detail first word")
check(problems("Project Phoenix done", [{"kind": "detail", "from": "Project Phoenix", "to": "the Phoenix work"}]), "detail smuggle")
check(problems("Ana said", [{"kind": "name", "from": "Ana", "to": "Ana"}]), "identity edit")
print("detail rule checks pass")

check(not problems("THIS IS BULLSHIT", [{"kind": "curse", "from": "BULLSHIT", "to": "NONSENSE"}]), "caps swap")
check(not problems("since September 3 it broke", [{"kind": "detail", "from": "since September 3", "to": "since September"}]), "month")
check(problems("this is shit", [{"kind": "curse", "from": "shit", "to": "AWFUL"}]), "caps non-swap")
print("caps and calendar checks pass")

from redact.core import merge_rules
raw = "this is bullshit and WTF, I am pissed off. Ana said so"
eds = merge_rules(raw, [{"kind": "name", "from": "Ana", "to": "Someone"}])
check(apply(raw, eds) == "this is nonsense and, I am angry. Someone said so", apply(raw, eds))
check(apply("THIS IS BULLSHIT", merge_rules("THIS IS BULLSHIT", [])) == "THIS IS NONSENSE", "caps")
print("profanity net checks pass")

# rigid formats: rule hits replace partial model edits, and a non-Luhn number is left alone
raw = "Card 4111 1111 1111 1111, order 1234 5678 9012 3456. password: WinterDemo!2026, API key: sk-test-7F9K2M4P8Q. IP 192.0.2.45. Lives at 2458 Maple Street, Apt 12B, Springfield, IL 62704."
eds = merge_rules(raw, [{"kind": "contact", "from": "4111 1111 1111", "to": "[phone removed]"},
                        {"kind": "place", "from": "2458 Maple Street", "to": "our post"}])
out = apply(raw, eds)
check(out == "Card [card removed], order 1234 5678 9012 3456. password: [secret removed], API key: [secret removed]. IP [IP removed]. Lives at [address removed].", out)
print("rigid format checks pass")

from redact.pipeline import chunks, locate_chunk
text = "Ana left.\n\nThen Ana came back. " + "word " * 160 + "end. tail here"
cs = chunks(text)
check(text[cs[0][0]:cs[0][1]] == "Ana left.\n\nThen Ana came back." and len(cs) == 3, cs)   # fragment joins next, within the size cap
check(chunks("Head\n\nBody text here.") == [(0, 21)], chunks("Head\n\nBody text here."))
long_a = "a " * 30 + "end."
check(len(chunks(long_a + "\n\n" + long_a)) == 2, "two real paragraphs stay apart")
# an edit from the second chunk must land on the second "Ana", not the first
two = "x " * 140 + "Ana went home.\n\n" + "y " * 140 + "Ana again."
c2 = chunks(two)
items, _ = locate_chunk(two, c2[1][0], c2[1][1], [{"kind": "name", "from": "Ana", "to": "she"}], 12)
check(len(c2) == 2 and items[0][0][0] == two.rindex("Ana"), (c2, items))
print("chunking checks pass")

check(apply("my manager, Jennifer Lee, who works", [{"kind": "name", "from": "Jennifer Lee", "to": ""}]) == "my manager, who works", "comma pair")
print("comma checks pass")

check(apply("another employee, Kevin Wu. Ok", [{"kind": "name", "from": "Kevin Wu", "to": ""}]) == "another employee. Ok", "comma before stop")
print("comma-stop checks pass")
