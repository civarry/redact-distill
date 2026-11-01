"""Run a model over a split and save its answers to results/<player>-<split>.jsonl (resumable).

    python run_model.py qwen                 # base Qwen3 0.6B, prompt only
    python run_model.py qwen-trained         # with the LoRA adapter in adapters/
    python run_model.py apple-fm             # Apple's on-device model through `fm`
"""

import argparse
import json
import subprocess
import time
from pathlib import Path

from redact.prompt import PROMPT, parse_reply

ROOT = Path(__file__).resolve().parent
QWEN = "mlx-community/Qwen3-0.6B-4bit"


class Qwen:
    """Greedy decoding. max_tokens defaults to 600: the trained model's longest reply on the test
    set was 171 tokens for a whole complaint (median 60), so 600 leaves room without waste."""

    def __init__(self, adapter=None, max_tokens=600, model=QWEN):
        """model: a base model plus adapter, or a merged model directory with adapter=None."""
        from mlx_lm import load, stream_generate
        from mlx_lm.sample_utils import make_sampler
        self.stream, self.sampler, self.max_tokens = stream_generate, make_sampler(temp=0.0), max_tokens
        self.model, self.tok = load(model, adapter_path=adapter)

    def run(self, raw, max_tokens=None):
        """Returns (reply text, finish reason): "stop" when the model finished, "length" when it
        hit the token limit and the reply is cut off."""
        msgs = [{"role": "system", "content": PROMPT}, {"role": "user", "content": raw}]
        prompt = self.tok.apply_chat_template(msgs, add_generation_prompt=True, enable_thinking=False)
        text, finish = "", None
        for r in self.stream(self.model, self.tok, prompt=prompt, max_tokens=max_tokens or self.max_tokens,
                             sampler=self.sampler):
            text += r.text
            finish = r.finish_reason or finish
        return text, finish

    def __call__(self, raw, max_tokens=None):
        return self.run(raw, max_tokens)[0]


class AppleFM:
    def __call__(self, raw):
        out = subprocess.run(["fm", "respond", "-g", "--no-stream", "-i", PROMPT, "--", raw],
                             capture_output=True, text=True)
        return out.stdout if out.returncode == 0 else f"ERROR: {out.stderr.strip()[:200]}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("player", choices=["qwen", "qwen-trained", "apple-fm"])
    p.add_argument("--split", default="test")
    p.add_argument("--adapter", default=str(ROOT / "adapters"))
    p.add_argument("--limit", type=int)
    a = p.parse_args()

    rows = [json.loads(l) for l in open(ROOT / "data" / "clean" / f"{a.split}.jsonl")][:a.limit]
    out_path = ROOT / "results" / f"{a.player}-{a.split}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    done = {json.loads(l)["id"] for l in open(out_path)} if out_path.exists() else set()
    model = {"qwen": lambda: Qwen(), "qwen-trained": lambda: Qwen(a.adapter), "apple-fm": AppleFM}[a.player]()
    model("warm up")                                 # load weights before timing anything
    with open(out_path, "a") as fh:
        for i, r in enumerate(rows):
            if r["id"] in done:
                continue
            t = time.perf_counter()
            text = model(r["raw"])
            ms = (time.perf_counter() - t) * 1000
            fh.write(json.dumps({"id": r["id"], "text": text, "edits": parse_reply(text), "ms": round(ms)}) + "\n")
            fh.flush()
            print(f"{i + 1}/{len(rows)} {r['id']} {ms:.0f} ms", flush=True)


if __name__ == "__main__":
    main()
