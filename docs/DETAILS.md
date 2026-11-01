# Technical details

A small on-device model (Qwen3 0.6B, 4-bit, plus a LoRA adapter) that protects people who write
anonymous workplace feedback. It removes names, identifying places and details, strong profanity
and contact info, and changes nothing else.

**Privacy Gateway:** the model also runs behind an organization-facing API that applies per-
organization policies and blocks anything it can't fully sanitize. See [GATEWAY.md](GATEWAY.md).

## How it works

The model never rewrites text. It answers with a list of edits, and code applies them:

```json
{"edits": [{"kind": "name", "from": "John", "to": ""}, {"kind": "place", "from": "Cebu", "to": ""}]}
```

```
in:  My manager John yelled at me again in front of the whole Cebu team, this is fucking ridiculous
out: My manager yelled at me again in front of the whole team, this is ridiculous
```

Every word the model doesn't name stays exactly as the employee wrote it, typos and ALL CAPS
included. Rules live in [`GUIDELINES.md`](../GUIDELINES.md) and are enforced in `redact/core.py`: a name can't come
back inside its replacement, curse swaps come from a fixed list, and edits that can't be found
are dropped. Rule-based nets add contacts (emails, phones, IDs) and common profanity the model
misses. Tests: `python -m tests.test_core`.

## Try it

In a browser:

```sh
.venv/bin/python app.py          # then open http://localhost:8765
```

Paste feedback and click "Clean it". The page shows what would be submitted, the original with
every edit highlighted by kind, and a list of edits you can untick to keep your own words. It
runs on this Mac only (bound to 127.0.0.1).

In the terminal:

```sh
.venv/bin/python redact_text.py "my manager John yelled at me in front of the Cebu team"
.venv/bin/python redact_text.py              # paste text, blank line to run, Ctrl-D to quit
.venv/bin/python redact_text.py --file note.txt
```

It prints the cleaned text and every edit.

Both run the full pipeline described below.

## Pipeline

```
document (original text never modified; every position refers to it)
 -> chunks           redact/pipeline.py chunks()
                     one paragraph per model call; long paragraphs split at sentence ends, then at
                     commas and conjunctions, then at a hard word cap (never between two capitalized
                     words); headings under 12 words join the next paragraph
 -> local detection  process_chunk(): the model, one chunk at a time
                     each reply read (redact/prompt.py read_reply), validated, located in its chunk
                     status per chunk: success | partial | truncated | unreadable | failed
                     one retry: a cut-off reply gets 1,200 tokens instead of 600; an unreadable reply
                     is retried on the chunk split in two (greedy decoding repeats the same input's
                     broken reply); complete edits from a broken reply are kept and the chunk is
                     reported as unchecked
 -> rule merge       redact/core.py merge_rules_at() with redact/sensitive.py: passwords and keys
                     (with or without "password:"), usernames and handles, birth dates, cards
                     (checksum), IPs, street addresses, emails, phones, IDs, profanity, and by policy
                     salaries and exact dates; rules win on any partial overlap, and for credentials,
                     usernames, birth dates, addresses and salaries the rule's marker replaces a model
                     edit around them (the model's wording there changed meanings: "born recently")
 -> registry         redact/entities.py: entities across chunks, exact repeats and parts of detected
                     names found elsewhere (safeguards below)
 -> redaction        core.apply_at(): the only implementation; the page asks the server via /apply
 -> validation       redact/checks.py on the cleaned text: leftover direct PII, registered entities
                     still present, combinations of indirect identifiers, large edits, unchecked parts
```

Registry safeguards: a first name shared by two detected people is never linked to either (still
removed, marked ambiguous); a matched first name followed by another surname is treated as a
different person; everyday words that are also names ("Mark the box") are matched only
mid-sentence; matching is case-sensitive; roles such as "my manager" are never linked to a name.

Policy (`redact/policy.py`, `--policy` on `app.py` and `redact_text.py`): credentials, usernames
and birth dates are always removed. Salary and exact dates follow the preset:

| preset | salary | exact dates ("November 1") |
|---|---|---|
| standard (default) | removed | kept, warned about |
| strict | removed | removed |
| lenient | kept, warned about | kept, warned about |

Job titles and small-group membership ("only two engineers from the migration team") are always
warnings, never removed, since removing them would erase what the feedback is about.

Validation keeps three categories apart: **direct PII** still present, **indirect identifiers**
(warned about in combination, or for an "only/first" claim), and **company information** such as
project names, which is listed but never treated as personal data. Passing the checks does not
mean the text is anonymous.

In the page, any unchecked part, or identifying information still in the text (for example
after unticking an edit), blocks Copy until the writer confirms they reviewed it. Validation masks
its own markers ("[secret removed]") so they are never mistaken for new findings. Edits over
12 words are flagged as large but still applied.

Input over 100,000 characters is refused with an error; nothing is ever processed partially.

Obfuscation (`redact/normalize.py`): detection runs on a normalized copy of the text and every
edit is mapped back to the original, which is never rewritten. The copy folds Unicode compatibility
forms (math alphabets, fullwidth, circled, small capitals), maps lookalike Cyrillic and Greek
letters inside Latin words (words fully in another script are left alone), drops invisible
characters and diacritics, and decodes HTML entities, simple tags, URL encoding (%66) and hex or
Unicode escapes (\x62, \u0062). A replacement that would cut through HTML tags takes the tags with
it. Invisible characters are also removed from the output. `tools/obfuscation_bench.py` generates
32 disguise techniques (fonts, lookalikes, invisible characters, separators, line breaks, masks,
encodings, and combinations) for 14 profanity targets in two sentence shapes and 4 kinds of
personal data: 964/964 caught with rules only and with the model. 22/22 lookalike-but-innocent
texts stay unchanged with rules only; with the model, 21/22 (it still calls "Moby Dick" a person,
the same weakness as with public figures).

The curse list lives in one place (`WORDS` and `ROOTS` in `redact/profanity.py`), and every
disguise technique applies to every word on it: English (the f-word family, shit, bitch, asshole,
motherfucker, bastard, cunt, whore, slut, douchebag, jackass, wanker, twat, bollocks, arsehole...)
and Filipino (putangina, tangina, gago, ulol, tarantado, punyeta, pakyu, kupal, kingina, inamo,
pakshet, punyemas, bwakanangina, anak ng puta). Words that are also ordinary (dick, cock, pussy,
prick) count only as insults ("you dick", "such a prick"), so "Dick Smith", "the cock crowed" and
"a pin prick" stay. Mild words are kept on purpose (damn, goddamn, hell, crap, idiot, leche,
bwisit). Slurs are not on the list yet. Encodings a human reader
can't read either (Base64, ROT13, hex) are out of scope: they don't expose anyone to the reader.

Profanity (`redact/profanity.py`) is matched after undoing disguises: joined words
(motherfucker, clusterfuck), masking (f*ck, bulls**t), leetspeak (sh1t, b!tch), stretched letters
(fuuuck), plus Filipino profanity (putangina, gago, ulol), while ordinary words with the same
letters stay (assess, class, shiitake, kung fu). Profanity caught on the test set: 100%.

Rule detectors (`redact/sensitive.py`) also cover international and landline phones, IBANs
(checksum), account numbers after a label, secrets after variable names (`AWS_SECRET_ACCESS_KEY=`),
connection strings, webhook URLs, emails and names inside URLs, profile URLs, MAC addresses, GPS
coordinates, and names that follow an honorific, a role or a greeting ("kuya ben", "my manager
Arnel", "Hi Sam"). Model edits are checked before use: a name's replacement must describe a
person, version numbers and product names ("Rose Gold theme") are not personal, a surname right
after an edited first name is included, and an age the model rewrote becomes [age removed].
Health, religion, orientation and similar sensitive data raise a warning.

Known misses to watch for:
- **The writer's own name** ("my name is Daniel Reyes"): training complaints almost never had
  writers naming themselves.
- Some places ("Cebu"), names in ALL CAPS, and details like tenure or dates.
- Text that isn't feedback (forms, headings like "T01"): the model was trained on complaints only.

## Results

200 test complaints from 5 industries no training example comes from (pharma sales, cruise
crew, vet clinic, law firm, e-commerce support), 548 labeled spans. Contacts and profanity rule
nets are on for every row (`score.py --net rules`).

| | caught | names | places | details | curses | fully safe | over-edits | clean texts left alone | median time |
|---|---|---|---|---|---|---|---|---|---|
| rules only | 6% | 0% | 0% | 0% | 92% | 16% | 0 | 32/32 | – |
| base Qwen 0.6B | 27% | 21% | 27% | 22% | 92% | 30% | 41 | 20/32 | 245 ms |
| Apple on-device model | 52% | 72% | 13% | 29% | 96% | 37% | 76 | 12/32 | 1,249 ms |
| trained Qwen 0.6B, model + rule nets | 85% | 94% | 82% | 58% | 96% | 71% | 18 | 32/32 | 446 ms |
| full pipeline, round 1 model | 89% | 97% | 87% | 66% | 96% | 75% | 20 | 32/32 | 481 ms |
| **full pipeline, round 2 model** (current) | **91%** | **98%** | **90%** | **70%** | **96%** | **78%** | **29** | **31/32** | 468 ms |

The full pipeline row comes from `eval_pipeline.py` scored with `score.py --net none`. One of its
over-edits is a pay amount ("$420") that the standard policy removes and the test labels keep.

"Fully safe" means not a single labeled span leaked from that complaint. The curse column is
mostly the rule net; without it, trained Qwen catches 71% of curses and base Qwen 25%.

What this shows:

- **Training works.** Base Qwen catches 1 in 5 names; trained, 94%, and it leaves every clean
  complaint untouched. Apple's model over-edits harmless phrases ("my team lead", "sucks") and
  its guardrails refuse some profane complaints, the exact input this tool exists for.
- **Details are the weak spot (58%).** Tenure, dates and "the only Filipina on the team" need
  judgment about what narrows things down. Most misses are here: "after eleven years of hitting
  target", "two weeks back from my knee surgery", "ticket 90211".
- **It is not safe enough to run unreviewed.** 29% of complaints still leak at least one span.
  The intended product shows the writer every edit before they submit, so they catch the rest.


### Round 2 training

Round 2 added 340 targeted complaints (writers naming themselves, casual place names, lowercase
and Taglish names, public figures and brands that must stay, ages, identifying details), written
and audited like round 1 (about 11% of lines corrected by the audit), and retrained on all 1,279
examples (960 steps; lowest validation loss at step 600). The test set is unchanged, so the
comparison is fair. Round 2 leaks less everywhere it can be measured and over-edits somewhat
more (mostly month references and company names):

| | round 1 | round 2 |
|---|---|---|
| test set, spans caught | 89.1% | **90.7%** |
| long documents, caught | 89.1% | **90.7%** |
| run-on text, caught | 78.8% | **84.3%** |
| ChatGPT's external cases (`tests/external/chatgpt_round1.jsonl`) | 42/48 | **45/48** |
| unseen cases (`tests/external/claude_unseen.jsonl`) | **18/21** | 16/21 |
| over-edits on the test set | **20** | 29 |

`adapters_best/` is the round 2 model; `adapters_round1_best/` is kept for comparison.

The round 2 model on its own, without the rules, registry and checks
(`results/qwen-trained-test-round2.jsonl`, `score.py --net none`): 86.3% of spans caught (names
96%, places 88%, details 65%, contacts 89%, profanity 50%), 70.5% of messages fully safe. The
full pipeline raises that to 90.9% and 78%.

Merging the adapter into the base model was tested and not adopted: merged into 4-bit weights it
dropped to 89.6% (the 4-bit rounding erases part of the trained correction), at full precision
90.5%, at 8-bit 90.1%. The adapter loaded on the 4-bit base is what all results use.

### Long documents

`bench.py` joins 5 test complaints into one document (40 documents, median 424 words) so every
labeled span's position is known. `single` sends the whole document in one call (the first app),
`v1` is paragraph chunking before the reliability upgrade (`bench_v1/`), `v2` is the current
pipeline. Run-on rows turn every sentence end and paragraph break into a comma, same length.

| | caught | over-edits | model calls | median s/doc | peak memory |
|---|---|---|---|---|---|
| single call | 42.5% | 7 | 40 | 1.03 | 1,908 MB |
| v1 chunking | 85.6% | 19 | 270 | 2.6 | 1,178 MB |
| **v2 pipeline** | **89.1%** | 21 | 272 | 2.6 | 1,178 MB |
| v1, run-on text | 40.1% | 8 | 40 | 1.15 | 1,902 MB |
| **v2, run-on text** | **77.9%** | 16 | 133 | 1.89 | 1,248 MB |

v2 costs the same as v1 on normal text. On run-on text v1 sent each document as one chunk and
missed most of it; v2 splits at clauses.

Tests: `python -m tests.test_core` and `python -m tests.test_pipeline` (mocked model, no GPU),
one test per failure found in the architecture audit.

## Data

Synthetic but realistic: written by Claude agents from scenario cards (industry, topic, tone,
writing style, length, edit load, traps like "mark the box", public figures and brand names).

1. `scenarios.py` makes the cards. Test cards use industries no training card uses.
2. Writer agents (`prompts/WRITER.md`) write and label one complaint per card into `data/gen/`.
3. `validate.py` rejects malformed labels and unmarked profanity or contacts.
4. Auditor agents (`prompts/AUDITOR.md`) review every line; `apply_audit.py` applies only
   corrections that keep the raw text byte-identical and pass the rules. A second pass
   (`prompts/ROLES.md`) removes **invented roles**: writers often replaced "Kofi" with "the head
   trainer" when the text never said so, which adds facts the employee didn't write. Audits
   changed about a third of all lines, mostly for this.

Final split: 999 training complaints (949 train, 50 validation) and 200 test complaints.

## Run it

Needs Python 3 on an Apple Silicon Mac (MLX).

```sh
python3 -m venv .venv && .venv/bin/pip install mlx-lm
python validate.py train --final && python validate.py test --final   # builds data/clean/
python make_sft.py                                                    # data/sft/
python -m mlx_lm lora -c lora.yaml                                    # ~25 min, writes adapters/
python run_model.py qwen-trained --adapter adapters_best              # round 2, step 600
python run_model.py qwen && python run_model.py apple-fm
python score.py --net rules results/*-test.jsonl
```

Round 1 trained 750 steps (best at step 450, `adapters_round1_best/`); round 2 trained 960
steps on round 1 plus round 2 data (best at step 600, `adapters_best/`). The `apple-fm` player needs Apple Intelligence on and the
`fm` terms accepted.

## Not done yet

- Identifying details are still the weakest category (70%).
- Public figures ("Jose Rizal") are still removed, and some company names now are too.
- The model sometimes picks a wrong neutral word: a customer replaced by "a coworker". The
  registry can't fix wording the model chose for a name it detected.
- A name that opens a sentence and was never detected ("Mark also investigated") is only warned
  about, not removed: at a sentence start it can't be told apart from the verb by rules alone.
- The registry links only exact repeats and parts of detected multi-word names; nicknames and
  initials ("Jen", "JL") are not linked.
- Context-risk patterns are English rules; they miss phrasings they don't list.
- Taglish input (English only for now).
- `ai4privacy/pii-masking-openpii-1m` (CC-BY-4.0) as an extra out-of-domain name test.
