# Privacy Gateway

A service that sits between data sources and downstream systems. Every submission is sanitized
under its organization's policy and validated; only results that pass go on. The distilled
Qwen3 0.6B model is one detection engine behind a stable interface, not the product.

Status: Phases 1 (API foundation) and 2 (policy engine) are implemented and tested. Docker and
PostgreSQL, webhook forwarding, persistent audit, reversible tokenization, async jobs and batch
are not built yet (see "Not built yet").

## Architecture

```
client ── POST /api/v1/sanitize ──▶ gateway/api.py
                                     │ API key (SHA-256, constant-time compare) → organization
                                     │ body size limit, schema validation (unknown fields rejected)
                                     │ policy: requested one must be authorized for the key
                                     ▼
                              gateway/orchestrator.py
                                     │ JSON → text fields with paths → one document
                                     │ declared fields (customer_name: PERSON) become seed detections
                                     │ rules_only fields (error logs) skip the model
                                     ▼
                     gateway/engines (PrivacyEngine interface)
                                     │ LocalMLXEngine: redact.pipeline + Qwen on MLX
                                     │ chunks, per-chunk status, retries, rules, entity registry
                                     ▼
                              policy transform per category
                                     │ keep | natural | redact [PERSON] | tokenize [PERSON_001]
                                     ▼
                              validation of the exact output
                                     │ incomplete analysis or leftover direct PII → blocked
                                     │ warnings → allow / hold for review / block, per policy
                                     ▼
                   completed | needs_review | blocked (blocked carries no data)
```

Modules: `gateway/api.py` (HTTP), `config.py` (environment), `policies.py` (policy files and key
authorization), `orchestrator.py` (decision logic), `engines/` (engine interface and adapters),
`logs.py` (structured logs that can only carry allow-listed fields), `keys.py` (key creation).
Detection, rules, registry and validation live in `redact/` and are shared with `app.py`.

## API

`POST /api/v1/sanitize`, with `X-API-Key: <key>` or `Authorization: Bearer <key>`:

```json
{
  "request_id": "req_123",
  "source": "customer_support",
  "policy_id": "support_default",
  "data": {"customer_name": "John Smith", "email": "john@example.com",
           "message": "John reported that his account was compromised."},
  "options": {"preserve_structure": true, "return_detection_metadata": false}
}
```

`data` may be a string, an object or a list, nested up to `GATEWAY_MAX_DEPTH`. Non-text values
pass through unchanged. Response (measured with the real model):

```json
{
  "request_id": "req_123",
  "status": "completed",
  "sanitized_data": {"customer_name": "[PERSON_001]", "email": "[EMAIL_001]",
                     "message": "[PERSON_001] reported that his account was compromised."},
  "forwardable": true,
  "summary": {"entities_detected": 3, "entities_redacted": 3, "warnings": 0},
  "reasons": [], "warnings": [],
  "processing": {"engine": "local_mlx", "policy_id": "support_default", "policy_version": 1,
                 "chunks": 1, "chunks_unchecked": 0, "duration_ms": 711}
}
```

| status | HTTP | sanitized_data | meaning |
|---|---|---|---|
| completed | 200 | yes | passed; `forwardable` is true if the policy allows forwarding |
| needs_review | 200 | yes | the policy holds it for a person to review; not forwardable |
| blocked | 422 | null | incomplete analysis, leftover PII, or warnings under a blocking policy; `reasons` says which |

Errors: 400 invalid JSON or fields, 401 missing or wrong key, 403 policy not authorized for the
key, 413 over a size limit (never truncated; nothing processed), 503 engine unavailable (nothing
processed), 500 internal error (no details, nothing passed through). `detections` (with
`return_detection_metadata`) lists category, action, position and source per detection, never the
original values. Tokens are consistent within one request and are not reversible in this version.

`GET /health` reports the process is up. `GET /ready` returns 503 unless policies, keys and the
engine are all loaded and the engine passed its warm-up.

## Policies

JSON files in `config/policies/`, checked at startup (an invalid policy stops the gateway):

| policy | strictness | summary | on warnings |
|---|---|---|---|
| feedback_default | 2 | natural minimal edits for anonymous feedback | allow, warnings returned to the writer |
| support_default | 2 | tokens for people and contacts; error text rules-only | allow |
| hr_default | 3 | tokens for people; IDs and contacts removed | hold |
| ai_prompt | 4 | everything personal tokenized before an external LLM | block |
| strict | 5 | placeholders everywhere, dates removed, manual review, no forwarding | block |

For `feedback_default`, the writer is the one who knows whether a detail like "the only nurse on
nights" is the point of the complaint, so warnings don't hold the submission; the client must show
them to the writer before submitting (the writer-facing page `app.py` does). Policies for data
about other people (support, HR) or bound for outside services keep holding or blocking.

Per category: `keep`, `natural`, `redact`, `tokenize`. Credentials, cards, birth dates,
usernames, emails, phones, IDs, IPs and addresses can never be `keep` or `natural`. `fields` maps
field names (glob patterns) to a category or `rules_only`. `engine_rules` sets salary and exact-
date handling. `review_triggers` picks which warnings count: `combination`, `likely_name`,
`large_edit`, `possible_name`, `special_category`.

Authorization lives in `config/organizations.json`: each API key (stored as a hash) lists the
policies it may use and a minimum strictness; a request naming any other policy gets 403. The
loader refuses a key whose allowed policies fall below its own minimum.

## Run it (Apple Silicon, local development)

```sh
python3.13 -m venv .venv
.venv/bin/pip install -r requirements/gateway.txt -r requirements/engine-mlx.txt -r requirements/dev.txt
python -m gateway.keys new          # put the sha256 in config/organizations.json, give the key to the client
.venv/bin/uvicorn gateway.api:app --host 127.0.0.1 --port 8800
curl localhost:8800/ready
```

Configuration is by environment variable; see `.env.example`. `GATEWAY_ENGINE=mock` exists for
tests and wiring and is refused when `GATEWAY_ENV=production`. MLX needs Metal, so the local
engine runs natively on macOS, not in a Linux container.

## Tests

```sh
.venv/bin/python -m tests.gateway.test_gateway     # 23 tests: API, auth, policies, fail-closed, no PII in logs
.venv/bin/python -m tests.test_pipeline            # 57 tests: engine pipeline
.venv/bin/python -m tests.test_core
```

External test cases (written by another AI, graded against the running gateway with the real
model). Only each case's request body is sent; any `curl` text in a case is never executed:

```sh
.venv/bin/python tools/grade_external.py tests/external/chatgpt_round1.jsonl
```

Round 1 (48 cases from ChatGPT): 39 passed at first, 42 after fixes. Of the remaining 6, three
are held for review by design (unique role, small group, unique responsibility: warned, not
removed), one is an age the model removed (now `[age removed]` instead of invented wording), one
is a public figure the model doesn't recognize, and one ("October review") is a debatable
expectation.

Gateway tests use `MockEngine`: the real pipeline, rules, registry, policy transform, validation and
HTTP layer run, with a scripted model. The safeguard tests were checked to fail when the
safeguard is removed (validation ignoring failures, policy authorization bypassed).

## Obfuscated input

Every field is checked on a normalized view (Unicode fonts, lookalike letters, invisible
characters and HTML entities folded), so a phone number with zero-width spaces inside or a
fullwidth email can't slip past the rules, including in `rules_only` technical fields. Edits apply
to the original text, and invisible characters are stripped from what is returned. Base64, ROT13
and similar encodings are not decoded.

## Not built yet

- Phase 3: Dockerfiles, Compose, PostgreSQL. MLX cannot run in a Linux container, so the plan is
  an HTTP engine service running natively on macOS, and a CUDA or CPU backend for Linux servers.
- Phase 4: webhook forwarding (destinations from admin config only, SSRF checks, retries,
  idempotency, delivery tracking).
- Phase 5: persistent audit records, roles, rate limiting, reversible tokenization with an
  encrypted, tenant-scoped vault.
- Phase 6: batch endpoint and async jobs.
- Phase 7: repository cleanup (needs a git baseline first).
