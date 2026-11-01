# redact-distill

A small AI model that runs on a laptop and removes names, places and other identifying details
from anonymous workplace feedback, so the person who wrote it stays anonymous.

```
Before:  My manager John yelled at me again in front of the whole Cebu team, this is fucking
         ridiculous. I've been here 11 years. Call me at 0917 555 0142.

After:   My manager yelled at me again in front of the whole team, this is ridiculous.
         I've been here years. Call me at [phone removed].
```

Everything else stays exactly as written: the complaint, the tone, even the typos.

## Results

Tested on 200 feedback messages the model never saw, from 5 industries it was never trained on.

| | Identifying details caught | Messages with nothing leaked |
|---|---|---|
| Base model, before training | 27% | 30% |
| Apple's on-device model | 52% | 37% |
| **This project** | **91%** | **78%** |

All three use the same fixed rules for contact details; this project adds the trained model plus the
checks described below.
By type: names 98%, contact details 100%, places 90%, other identifying details 70%.

It runs fully offline on a Mac in about half a second per message, using about 1.2 GB of
memory. It also passed 45 of 48 test cases written independently by ChatGPT, and caught all
516 disguised variants in the obfuscation benchmark (`tools/obfuscation_bench.py`).

## How it works

1. **A small model, trained for one job.** Qwen3 0.6B was fine-tuned on 1,339 realistic
   feedback messages, written and checked by Claude.
2. **The model never rewrites text.** It only lists what to replace, and code makes the
   changes, so nothing the writer didn't need changed can be altered.
3. **Fixed rules back it up.** Emails, phone numbers, card numbers, passwords, ID numbers and
   profanity (including disguised forms like "f*ck", "sh1t", "motherfucker" and Filipino
   profanity) are caught by rules, not left to the model.
4. **Disguises don't work.** Text is normalized before checking, so "fonts" like 𝐦𝐨𝐭𝐡𝐞𝐫,
   ｆｕｌｌｗｉｄｔｈ letters, lookalike letters from other alphabets, invisible characters inside a
   phone number, words broken up with spaces, dots, line breaks or HTML tags, and URL or hex
   codes are all caught. Invisible characters are removed from the output,
   since they can carry a hidden fingerprint of the writer.
5. **Nothing is sent unchecked.** Long text is split into parts, every part is checked, and
   anything that couldn't be fully cleaned is flagged instead of passed through.

## Try it

Needs an Apple Silicon Mac and Python 3.13.

```sh
python3.13 -m venv .venv
.venv/bin/pip install -r requirements/engine-mlx.txt -r requirements/gateway.txt
.venv/bin/python app.py          # then open http://localhost:8765
```

Paste some feedback, click **Clean it**, and review every change before copying.

## For organizations

The same engine runs behind a **Privacy Gateway**: an API that cleans data under each
organization's policy before it reaches HR systems, ticketing tools or outside AI services.
See [docs/GATEWAY.md](docs/GATEWAY.md).

## Limits

- Not every identifying detail is caught (70% for details like "the only nurse on nights").
  That's why the writer reviews each change before submitting.
- Some public figures and company names are removed when they shouldn't be.
- English, with light Filipino (Taglish) support.

## More

- [docs/DETAILS.md](docs/DETAILS.md): full results, training data, benchmarks and design decisions
- [docs/GATEWAY.md](docs/GATEWAY.md): the gateway API, policies, security and tests
- [GUIDELINES.md](GUIDELINES.md): the labeling rules the model was trained on
