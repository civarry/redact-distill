"""Turn data/clean/train.jsonl into chat-format files for mlx_lm lora (data/sft/{train,valid}.jsonl).

Each example: the system prompt every model gets, the raw complaint, and the labeled edits as the
answer. Validation rows come from the training split; the test split is never touched here.

    python make_sft.py
"""

import json
import random
from pathlib import Path

from redact.prompt import PROMPT, reply

ROOT = Path(__file__).resolve().parent


def main():
    rows = [json.loads(l) for l in open(ROOT / "data" / "clean" / "train.jsonl")]
    random.Random(7).shuffle(rows)
    n_valid = 50
    out = ROOT / "data" / "sft"
    out.mkdir(parents=True, exist_ok=True)
    for name, part in (("valid", rows[:n_valid]), ("train", rows[n_valid:])):
        with open(out / f"{name}.jsonl", "w") as f:
            for r in part:
                f.write(json.dumps({"messages": [
                    {"role": "system", "content": PROMPT},
                    {"role": "user", "content": r["raw"]},
                    {"role": "assistant", "content": reply(r["edits"])},
                ]}, ensure_ascii=False) + "\n")
        print(f"{name}: {len(part)} examples")


if __name__ == "__main__":
    main()
