"""What the organization wants done with sensitive attributes that are not names.

Some things are always removed, whatever the policy: credentials (passwords, tokens, keys),
usernames and account handles, and birth dates. They identify or endanger a person directly.

Other attributes depend on the organization. Each is "remove" (replaced by a marker such as
[salary removed]) or "warn" (kept, and listed as a privacy warning for the writer to judge):

- salary:      pay amounts near words like salary, pay, wage, bonus
- exact_dates: calendar dates such as "November 1" or "March 3, 2024"
- age:         "54 years old", "aged 54", "Juan dela Cruz, 54," ("warn" still replaces an age the
               model edited with [age removed], so the model can't reword it into something false)

Job titles and small-group membership ("only two engineers from the migration team") are always
warnings, never removed: removing them would erase what the feedback is about.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    name: str = "standard"
    salary: str = "remove"
    exact_dates: str = "warn"
    age: str = "warn"


PRESETS = {
    "standard": Policy("standard", salary="remove", exact_dates="warn"),
    "strict": Policy("strict", salary="remove", exact_dates="remove", age="remove"),
    "lenient": Policy("lenient", salary="warn", exact_dates="warn"),
}
