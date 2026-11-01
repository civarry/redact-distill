# Brief: second pass for invented roles

The labeled data has already been audited once. This pass checks only one thing: **name
replacements that invent a role.** Read the "Never invent a role" rule in `GUIDELINES.md`.

For every `[[name:...|replacement]]` mark in each line:

- The replacement may use a role **only if the text states it** for that person: "my manager
  Rodel", "our foreman Tito", "Dr. Reyes" (the doctor), "Coach Lev" (the coach), "Sgt. Cruz"
  (the sergeant), "Rodel, who runs payroll" (the payroll person). Reasonable wording of a
  stated role is fine ("my sup Rodel" -> "my sup").
- "Ma'am", "Sir", "Kuya", "Ate", "Mr.", "Ms." are respect, not roles. They don't support
  "my manager" or "my supervisor".
- If no role is stated, use "someone", "a coworker" (only if the person clearly works there),
  "a customer" or "a patient" (only if the text says so), or a pronoun that matches the text.
- Keep the writer's style: ALL CAPS stays caps, a sentence start stays capitalized, and the
  sentence must still read. Use the same replacement for the same person throughout a line.

Change nothing else. Other marks were already audited, unless you see an obvious leak (an
unmarked name), which you may also fix.

## Output

One JSON line per input line, in order, to the output file you're given:
`{"id": ..., "verdict": "ok"}` or `{"id": ..., "verdict": "fix", "marked": "<full corrected line>", "why": "..."}`.
Write it with a short Python script (`json.dumps`). The employee's raw text must stay byte-identical.
Then run the check command you're given and fix any failure.

Reply with only: counts of ok / fix.
