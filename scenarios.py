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


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["train", "test", "pilot"], required=True)
    p.add_argument("--batches", type=int, default=1)
    p.add_argument("--size", type=int, default=50)
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args()
    industries = TEST_INDUSTRIES if a.split == "test" else TRAIN_INDUSTRIES
    seed = {"train": 1000, "test": 2000, "pilot": 3000}[a.split] + a.seed
    out = Path(__file__).resolve().parent / "data" / "scenarios"
    out.mkdir(parents=True, exist_ok=True)
    for b in range(a.batches):
        rng = random.Random(seed * 100 + b)
        cards = [{"id": f"{a.split}-{b:02d}-{i:02d}", **card(rng, industries)} for i in range(a.size)]
        path = out / f"{a.split}_{b:02d}.json"
        path.write_text(json.dumps(cards, indent=1))
        print(path)


if __name__ == "__main__":
    main()
