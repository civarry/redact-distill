# Brief: write and label anonymous workplace feedback

You're making training and test data for a small on-device model that protects employees who
write anonymous feedback. It removes names, identifying places and details, profanity and
contact info, and changes nothing else. People will rely on it, so the data must be
**realistic** and the labels must be **exactly right**.

Read `GUIDELINES.md` first. It is the labeling spec; follow it to the letter.

## Your job

You get a file of scenario cards. For **each card**, write one piece of feedback as a real
employee would type it into an anonymous form, then label it with the markup from
`GUIDELINES.md`. Every card produces exactly one line.

Each card says: industry, topic, tone, writing style, length, how many edits it should
contain, and sometimes a trap to include (something that looks sensitive but must NOT be
marked), a contact detail, or an identifying detail.

## Make it sound like a real person, not a model

Each card is a different person. Write like them, not like an assistant:

- **Concrete specifics.** Real people say what happened: "told me in front of the 6am huddle
  that I'm the reason the queue is red", "₱2,300 short on my 15th payout", "the forklift
  brake has been bad since the 3rd". Shift times, amounts, product names, systems, what
  exactly was said.
- **No assistant habits.** No "I hope this message finds you well", no tidy closing
  summary, no "on one hand / on the other hand", no "I want to emphasize", no em dashes, no
  perfectly balanced paragraphs. Real feedback often starts mid-thought and ends abruptly.
- **Messiness matches the card.** If the style is "run-on with typos", make realistic typos
  (teh, recieve, alot, dont, its/it's mixups) and keep them in the labeled text. If it's
  ALL CAPS when angry, use caps. If it's non-native English, use natural slips, not a parody.
- **Names that fit real workplaces:** a realistic mix of Filipino, Indian, Chinese,
  Vietnamese, Hispanic, Anglo, Arabic and African names, plus nicknames (Jojo, Bea, Kuya Rom,
  Ma'am Liza, Sir Dan, "Big Mike"). Don't reuse a name within your batch, and follow the name hint you're given so batches don't all use the same names. Titles like
  "Ma'am", "Sir", "Dr." or "Engr." go inside the mark with the name: `Ma'am [[name:Liza|]]` is
  wrong because it leaves "Ma'am" dangling. Write `[[name:Ma'am Liza|she]]`, and never replace a name with a role the text doesn't state.
- **Varied content.** Mix complaints that are fair, unfair, petty, serious, confused, and
  sometimes praise. Not every writer is articulate or right.

## Focus (round 2 cards)

Some cards have a "focus" and a "focus_instruction". That is the main thing the card is testing:
follow the instruction closely and make it realistic, not a parody.

## Hit the card's edit count

"none" means **zero marks**: the text may still have traps (brands, job titles, mild words)
but nothing that needs editing. "light" is 1 to 2 marks, "medium" 3 to 5, "heavy" 6 or more.
A repeated name counts once per occurrence. Every mark must be justified by the guidelines;
never mark something just to hit the count, and never leave something unmarked that should be.

## Output

Write all lines to the output file you're given, as JSON Lines, one object per card in card
order:

```json
{"id": "pilot-00-03", "marked": "my sup [[name:Rodel|]] keeps ..."}
```

Write the file with a short Python script (`json.dumps` each record) so quotes and newlines
are escaped correctly. Paragraph breaks inside a complaint are `\n`.

## Check your work

Run `python3 validate.py <split>` from the project folder. Fix every REJECT line it prints for
your ids and run it again until none of yours are rejected. Then review the "unmarked
capitalized words" list: if any of them is a person's name or an identifying place in your
lines, mark it. Finally, reread every line once against the guidelines: the validator can't
see a missed detail or a wrongly marked trap.

Reply with only: how many lines you wrote, and any card you found ambiguous and how you
decided it.
