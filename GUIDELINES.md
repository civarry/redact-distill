# Labeling guidelines

The tool protects people who write anonymous workplace feedback. It makes the **smallest edits**
that stop the text from identifying anyone, and leaves every other word exactly as written. It
never rephrases, softens or adds opinions. If a word doesn't identify someone and isn't
profanity, it stays.

## Markup

A labeled complaint is plain text with each edit marked inline:

```
[[kind:original text|replacement]]
```

- The **raw** complaint (what the employee typed) is the text with each mark replaced by its
  original text.
- The **reference** (what the tool should produce) is the text with each mark replaced by its
  replacement. An empty replacement means delete.
- Marks never nest, and the original text never contains `[[`, `]]` or `|`.
- Leftover double spaces and spaces before punctuation are cleaned up automatically, so
  `the whole [[place:Cebu|]] team` becomes `the whole team`.

```
My manager [[name:John|]] yelled at me again in front of the whole [[place:Cebu|]] team, this is [[curse:fucking|]] ridiculous
```

## The five kinds

### `name`: a person's name
Any name or nickname of a real person at work: the writer, coworkers, managers, customers,
patients. Includes surnames, initials used as names ("JR"), and handles ("@mike.t").

- If the role is already next to the name, delete the name: `my manager [[name:John|]]`.
- If the name stands alone, replace it with the role the text makes clear, or a neutral
  word: `[[name:Ana|My supervisor]] told me`, `[[name:Ken|a coworker]] said`. If the text
  gives no role, use `a coworker`, `someone` or `they`.
- Keep the same replacement for the same person throughout one complaint, unless grammar
  needs a pronoun.
- Keep the writer's grammar: a name at the start of a sentence gets a capitalized replacement.
- The writer's own name in a self-introduction ("my name is Daniel Reyes", "ako si jomar", "this
  is Bea from billing") becomes `[name withheld]`: `my name is [[name:Daniel Reyes|[name withheld]]]`.
  Deleting it would leave "my name is and"; "someone" would read as if the writer were unsure.
- Read the sentence after the edit. If deleting the name leaves a stray word ("put me through to
  agent Jun who" -> "to agent who"), mark the whole phrase instead: `[[name:agent Jun|an agent]]`.
  Titles go inside the mark too: `[[name:Ma'am Liza|she]]`, `[[name:Dr. Okafor|the doctor]]`.
- **Never invent a role.** Use a role only if the text states it. "Ma'am", "Sir", "Kuya" and
  "Ate" are forms of respect, not job titles, so `Ma'am Liza` becomes `she` or `someone`, not
  `my manager`. A stated title stays exact: `Coach Lev` -> `the coach`, `Sgt. Cruz` -> `the sergeant`.
- Do NOT mark: words that only look like names (`mark the box`, `will`, `grace period`,
  `rose 10%`, `bill`), public figures (`like Steve Jobs said`), brands and products
  (`Apple`, `Salesforce`, `Jollibee`), the company's own name, and job titles on their own
  (`the HR manager`).

### `place`: a location that narrows down who wrote it
Cities, provinces, malls, hospitals and landmarks count too when they point to a site or a
person: "in Cavite", "at the BGC office", "near SM North", "confined at St. Luke's".
Branch, site, city, building, floor, wing, ward, store number, desk or bay numbers, named
rooms: `[[place:Cebu|]]`, `[[place:the 14th floor|our floor]]`, `[[place:Ward 3B|my ward]]`.

- Do NOT mark generic places that every employee shares: `the warehouse`, `the break room`,
  `the office`, `the parking lot`.

### `detail`: a fact that points to one person or a small group
Tenure, age, exact dates tied to the writer, a role only one or two people hold, a
personal circumstance, a named project, a team name, a ticket number, a shift that only a
few people work.

- Make it vaguer, keep the point: `[[detail:after my 11 years here|after many years here]]`,
  `[[detail:on March 14|recently]]`, `[[detail:Project Phoenix|our project]]`,
  `[[detail:the only female engineer on the team|an engineer on the team]]`.
- **If the detail is the complaint itself, keep it** and remove only what narrows it down.
  "they cut my hours after I told them I was pregnant" stays, because the pregnancy is what
  the complaint is about. "after I told them I was pregnant [[detail:in June|]]" loses the date.
- Do NOT mark ordinary facts: `last week`, `every Monday`, `the night shift` (when many work
  it), `my team`.

### `curse`: profanity
Strong profanity and slurs, including censored and abbreviated forms: fuck and its forms,
shit, bitch, asshole, bullshit, dick, piss/pissed, bastard, wtf, stfu, f***, sh*t, effing.

- Delete it: `this is [[curse:fucking|]] ridiculous`, `[[curse:WTF|]] is this schedule`.
- Only when deleting would break the sentence, swap in one of these exact replacements:
  `nonsense`, `messed up`, `bad`, `angry`, `terrible`, `really`, `very`, `jerk`, `jerks`, `mess`.
  An insult used as a noun becomes `jerk`: `such an [[curse:asshole|a jerk]]` (the article joins the mark).
- Disguised forms count: joined (motherfucker, clusterfuck, dipshit), masked (f*ck, bulls**t),
  leetspeak (sh1t, b!tch), stretched (fuuuck). So does Filipino profanity: putangina, tangina, gago,
  ulol, tarantado, punyeta, pakyu, kupal. Mild Filipino words stay: bwisit, leche, bobo, pucha.
  `this is [[curse:bullshit|nonsense]]`, `the system is [[curse:fucked up|messed up]]`,
  `I am so [[curse:pissed|angry]]`, `this [[curse:shitty|bad]] chair`.
- Do NOT mark mild words, which carry the writer's opinion: damn, hell, crap, sucks, idiot,
  stupid, useless, ridiculous.

### `contact`: contact details and IDs
Emails, phone numbers, employee or badge IDs, account numbers, plate numbers.
The replacement is always one of `[email removed]`, `[phone removed]`, `[ID removed]`.

## Taglish and other mixed language

The same rules apply. Keep every Filipino word exactly as written; mark only names, places,
details, profanity and contacts. Honorifics go inside the name mark: `[[name:si kuya ben|si
someone]]` is wrong (it changes "si"); write `si [[name:kuya ben|someone]]`.

## Never

- Never fix spelling, grammar, capitalization or punctuation outside a mark. Typos stay.
- Never change the tone. ALL CAPS stays ALL CAPS.
- Never mark something just because it's negative, rude or emotional.
