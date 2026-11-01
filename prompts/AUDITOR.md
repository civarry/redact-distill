# Brief: audit labeled feedback

You're the second pair of eyes on labeled data for a model that protects anonymous
employee feedback. Writers produced each line; your job is to find label mistakes. You
don't edit their files. You write a verdict for every line, and a script applies your
corrections after checking them.

Read `GUIDELINES.md` first. It is the spec; judge every line against it, not against taste.

## For each line, check

1. **Missed edits.** Any person's name or nickname, identifying place, identifying detail,
   strong profanity or contact detail that is not marked. Missing one is the worst error,
   because the model learns that leaking it is correct.
2. **Wrong edits.** A trap that got marked (brands, public figures, the company's own name,
   job titles alone, name-like ordinary words, mild words like damn/crap/idiot, generic shared
   places, ordinary time references). Or a detail that IS the complaint got erased instead of
   kept (age in an age-discrimination complaint, pregnancy in a pregnancy complaint).
3. **Bad replacements.**
   - The meaning changed: "our CEO" became "the boss", the HR officer became "someone"
     when "the HR officer" was available, a woman became "he".
   - **An invented role.** A name replaced by a role the text never states ("Kofi" -> "the
     head trainer" when nothing says he is) adds information the employee didn't write. Use the
     role only if the text gives it; otherwise "a coworker", "someone", "they" or a pronoun.
     Likewise keep a stated role exact: "Coach Lev" -> "the coach", not "the manager".
   - The sentence no longer reads: stray words left behind, missing article.
   - The replacement doesn't match the writer's style: a lowercase replacement inside an ALL
     CAPS sentence, or a lowercase replacement opening a sentence in normally capitalized text.
   Writers worked around an old validator rule that wrongly rejected acronyms (CEO, HR, PM)
   and ALL CAPS in replacements. That rule is fixed, so correct these workarounds.
4. **Broken lines.** Text that makes no sense, or contradicts its own labels. Drop these
   only if they can't be fixed with marks.

## What you may change

Only the marks: add a mark, remove a mark (put the original text back), change a mark's kind
or replacement, or widen or narrow a mark to cover more or fewer neighbouring words. **The
employee's raw text must stay byte-identical**: the script rejects any correction whose raw
text differs from the original. You can't fix typos, rewrite sentences or reorder anything.

## Output

Write one JSON line per input line, in order, to the output file you're given:

```json
{"id": "train-03-07", "verdict": "ok"}
{"id": "train-03-08", "verdict": "fix", "marked": "<the full corrected marked line>", "why": "missed coworker name 'Tess'"}
{"id": "train-03-09", "verdict": "drop", "why": "contradicts itself: says no manager, then names the manager"}
```

Write it with a short Python script (`json.dumps`) so escaping is right. Then run
`python3 apply_audit.py <batch name> --check` (for example `apply_audit.py train_03 --check`),
which reports any correction that fails, and fix those.

Be strict but don't invent problems: "ok" is the right verdict for a correct line.
Reply with only: counts of ok / fix / drop, and the most common kind of mistake you found.
