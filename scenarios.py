"""Scenario cards: one per complaint, so batches cover the space instead of one comfortable pattern.

Test batches use industries no training batch ever sees, so the test measures whether the model
learned the rules or memorized a workplace.

    python scenarios.py --split train --batches 24 --size 50
    python scenarios.py --split test --batches 5 --size 40
"""

import argparse
import json
import random
from pathlib import Path

TRAIN_INDUSTRIES = [
    "BPO / call center (voice support)", "hospital nursing", "retail clothing store", "fast food restaurant",
    "software company", "bank branch", "electronics factory", "warehouse and logistics", "public high school",
    "hotel front desk and housekeeping", "construction site", "government office", "airline ground crew",
    "restaurant kitchen", "marketing agency", "early-stage startup", "university administration",
    "security guard agency", "supermarket", "insurance claims office", "telecom field technicians",
    "food delivery riders", "dental clinic", "gym and fitness center", "accounting firm",
]
TEST_INDUSTRIES = [
    "pharmaceutical sales", "cruise ship crew", "veterinary clinic", "law firm", "e-commerce seller support",
]
TOPICS = [
    "a manager who shouts or humiliates people", "favoritism in promotions or shift assignments",
    "unpaid overtime", "late or wrong salary", "unsafe working conditions", "sexual harassment",
    "age, gender or religious discrimination", "understaffing and burnout", "last-minute schedule changes",
    "denied leave", "broken equipment nobody fixes", "bullying by a coworker", "an unfair performance review",
    "micromanagement", "no training for new hires", "a toxic group chat", "someone stealing credit for work",
    "unclear or changing policies", "dirty restrooms or facilities", "praise for a coworker who helped",
    "a suggestion to improve a process", "fear of layoffs", "return-to-office rules",
    "retaliation after reporting a problem", "a customer or patient abusing staff", "pressure to hit quotas",
]
TONES = ["calm and factual", "frustrated", "furious", "sarcastic", "tired and defeated", "anxious",
         "polite but firm", "appreciative"]
STYLES = [
    "clean, well-written English", "all lowercase with little punctuation", "run-on sentences with typos",
    "short and blunt", "rambling, jumps between points", "formal and stiff", "bullet points",
    "texting shorthand (u, ppl, rn, idk)", "bursts of ALL CAPS when angry", "non-native English, small grammar slips",
]
LENGTHS = ["1 to 2 sentences", "one short paragraph (40-80 words)", "one long paragraph (80-150 words)",
           "two or three paragraphs (150-250 words)"]
# How much there is to edit. "none" teaches the model to leave clean text alone.
LOADS = [("none", 0.14), ("light: 1 to 2 edits", 0.36), ("medium: 3 to 5 edits", 0.34),
         ("heavy: 6 or more edits", 0.16)]
TRAPS = [
    "the verb 'mark' or 'will' or a name-like word used normally (grace period, bill, rose, frank, sue, max)",
    "a public figure or celebrity mentioned in passing", "a brand, product or software name (Excel, SAP, Grab, Slack)",
    "the company's own name", "a job title on its own with no name (the HR manager, our supervisor)",
    "a generic shared place (the break room, the parking lot)", "an ordinary time reference (last week, every Monday)",
    "mild words that stay (damn, crap, sucks, idiot)",
]


# Round 2: each card targets a weakness measured on the test set and the external test cases.
FOCUS = [
    ("identifying details", 0.25, "Include 2 or more identifying details (tenure, an exact date, a role only one person "
     "holds, a team name, a small group, an age). Mark them as detail and make them vaguer, unless the detail IS "
     "the complaint (then keep it and remove only what narrows it down)."),
    ("place names", 0.15, "Mention places casually, the way people do: a city, province, mall, hospital, landmark or "
     "site name ('in Cavite', 'at the BGC office', 'near SM North', 'our Iloilo branch'). Mark each as place."),
    ("writer names themselves", 0.15, "The writer gives their own name somewhere: 'my name is...', 'this is... from "
     "billing', a sign-off ('- Jomar'), or a nickname. Mark it as name like any other name."),
    ("lowercase names", 0.10, "Write casually with names in lowercase or texting style ('si kuya ben', 'told marco', "
     "'ate joy'). Mark them as name, honorifics included."),
    ("taglish", 0.10, "Write in light Taglish: mostly English with natural Filipino words and phrases mixed in. Same "
     "labeling rules; keep every Filipino word exactly as written."),
    ("public figure and brand traps", 0.15, "Include 2 or more things that look like names but must NOT be marked: "
     "public figures or celebrities (local or international), brands and products named like people (Rose Gold "
     "theme, Grace period, Will in a question), software and versions. Mark only real people at work."),
    ("ages", 0.10, "Include an age in some form ('I'm 26', 'a 54-year-old patient', 'aged 40'). If the age is the "
     "complaint (age discrimination), keep it; otherwise mark it as detail and replace it with a vague but TRUE "
     "phrase ('in my fifties' only if 54) or delete it. Never invent a different age."),
]


def card(rng, industries):
    load = rng.choices([l for l, _ in LOADS], [w for _, w in LOADS])[0]
    c = {"industry": rng.choice(industries), "topic": rng.choice(TOPICS), "tone": rng.choice(TONES),
         "style": rng.choice(STYLES), "length": rng.choice(LENGTHS), "edits": load}
    if rng.random() < 0.6:
        c["include_trap"] = rng.choice(TRAPS)
    if load != "none" and rng.random() < 0.1:
        c["include_contact"] = True
    if load.startswith(("medium", "heavy")) and rng.random() < 0.4:
        c["include_detail"] = True
    return c


def card2(rng, industries):
    c = card(rng, industries)
    name, _, instruction = rng.choices(FOCUS, [w for _, w, _ in FOCUS])[0]
    if c["edits"] == "none" and name != "public figure and brand traps":
        c["edits"] = "light: 1 to 2 edits"       # a focus needs something to mark
    c["focus"] = name
    c["focus_instruction"] = instruction
    return c


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["train", "test", "pilot", "train2"], required=True)
    p.add_argument("--batches", type=int, default=1)
    p.add_argument("--size", type=int, default=50)
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args()
    industries = TEST_INDUSTRIES if a.split == "test" else TRAIN_INDUSTRIES
    seed = {"train": 1000, "test": 2000, "pilot": 3000, "train2": 4000}[a.split] + a.seed
    out = Path(__file__).resolve().parent / "data" / "scenarios"
    out.mkdir(parents=True, exist_ok=True)
    for b in range(a.batches):
        rng = random.Random(seed * 100 + b)
        make = card2 if a.split == "train2" else card
        cards = [{"id": f"{a.split}-{b:02d}-{i:02d}", **make(rng, industries)} for i in range(a.size)]
        path = out / f"{a.split}_{b:02d}.json"
        path.write_text(json.dumps(cards, indent=1))
        print(path)


if __name__ == "__main__":
    main()
