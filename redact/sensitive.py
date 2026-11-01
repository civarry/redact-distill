"""Deterministic detectors for sensitive values a language model must not be trusted with:
credentials, usernames, birth dates, and (by policy) salaries and exact dates.

Each detector returns (start, end, edit) with the exact value's span, so the rest of the
sentence stays: "with password Winter2026! and" -> "with password [secret removed] and".
"""

import re

from .policy import Policy

MONTH = (r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
         r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?")
DATE = (rf"(?:{MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+(?:19|20)\d\d)?"
        rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTH}(?:,?\s+(?:19|20)\d\d)?"
        r"|\d{1,2}[/-]\d{1,2}[/-](?:19|20)?\d\d|(?:19|20)\d\d-\d\d-\d\d)")

# Words that follow "password" in ordinary sentences and are not passwords.
NOT_SECRET = set("""reset resets change changed changes policy policies manager managers expired expires
again field fields rule rules requirement requirements prompt prompts screen page form protected
protection recovery strength hint hints update updated twice yet anymore every always never""".split())

SECRET_LABEL = re.compile(
    r"(?i)\b(?:password|passwd|passphrase|passcode|pwd|pw|pin|api[ _-]?key|access[ _-]?key|secret(?:[ _-]?key)?|"
    r"token|auth(?:entication)?[ _-]?code)\b(?:[ \t]+(?:is|was|of|reads)\b)?[ \t]*[:=]?[ \t]*[\"'`]?"
    r"(?!\[)(?P<v>[^\s\"'`,;]{4,}?)[\"'`]?(?=[.,;)]?(?:\s|$))")
SECRET_FORMAT = re.compile(r"\b(sk-[A-Za-z0-9-]{8,}|ghp_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|xox[bp]-[A-Za-z0-9-]{10,}"
                           r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b")
USER_LABEL = re.compile(
    r"(?i)\b(?:username|user\s?name|user\s?id|userid|login|handle|user)\b"
    r"(?:[ \t]+(?:is|was|named|called)\b)?[ \t]*[:=]?[ \t]*[\"'`]?(?P<v>[A-Za-z0-9][A-Za-z0-9._-]{2,}[A-Za-z0-9])")
SNAKE_HANDLE = re.compile(r"(?<![\w.@/-])(?=[A-Za-z0-9_]*[a-z])[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*[A-Za-z0-9]"
                          r"(?![\w@/-])(?!\s*[=:])")
AT_HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_][A-Za-z0-9_.]{2,}[A-Za-z0-9_]")
BIRTH = re.compile(rf"(?i)\b(?:born(?:\s+on|\s+in)?|date\s+of\s+birth|d\.?o\.?b\.?|birth\s?date|birthday)\b"
                   rf"\s*(?:is|was|:)?\s*(?P<v>{DATE}|(?:19|20)\d\d)")
MONEY = re.compile(r"(?:(?:NT|US|HK|S|A|C)\$|\$|₱|€|£|¥|\b(?:PHP|NTD|TWD|USD|EUR|GBP|SGD)\s?)\s?\d{1,3}(?:[,\s]\d{3})*"
                   r"(?:\.\d+)?(?:\s?(?:k|K|M|million))?"
                   r"|\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\s?(?:pesos|dollars|NTD|TWD|USD|PHP|euros|yuan)\b"
                   r"|\b\d+(?:\.\d+)?\s?[kK]\s?(?:a|per)\s?(?:month|year)\b")
PAY_WORDS = re.compile(r"(?i)\b(?:salary|salaries|pay|paid|payslip|payroll|wage|wages|earn|earns|earning|"
                       r"compensation|income|raise|bonus|rate|monthly|annual|per\s+(?:month|year|hour)|"
                       r"a\s+(?:month|year)|hourly|package|offer)\b")
EXACT_DATE = re.compile(rf"\b{DATE}\b")
ALLOWED_HANDLES = {"e_mail"}


def _looks_secret(v):
    if v.lower() in NOT_SECRET or v.lower().rstrip(".!") in NOT_SECRET:
        return False
    return bool(re.search(r"\d", v) or re.search(r"[^\w]", v) or (re.search(r"[A-Z]", v[1:]) and re.search(r"[a-z]", v)))


def _looks_handle(v):
    return bool(re.search(r"[_\d.]", v)) and not re.fullmatch(r"\d+", v)


def credentials(raw):
    hits = []
    for m in SECRET_LABEL.finditer(raw):
        v = m.group("v")
        if _looks_secret(v):
            hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": v, "to": "[secret removed]"}))
    for m in SECRET_FORMAT.finditer(raw):
        hits.append((m.start(1), m.end(1), {"kind": "contact", "from": m.group(1), "to": "[secret removed]"}))
    return hits


def usernames(raw):
    hits = []
    for m in USER_LABEL.finditer(raw):
        v = m.group("v")
        if _looks_handle(v) and "@" not in v:
            hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": v, "to": "[username removed]"}))
    for pat in (SNAKE_HANDLE, AT_HANDLE):
        for m in pat.finditer(raw):
            if m.group(0).lower() not in ALLOWED_HANDLES:
                hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[username removed]"}))
    return hits


def birth_dates(raw):
    return [(m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[birth date removed]"})
            for m in BIRTH.finditer(raw)]


def salaries(raw):
    """Money amounts with a pay word nearby in the same clause (commas end a clause, so a
    lunch price after "per month," is not a salary)."""
    hits = []
    for m in MONEY.finditer(raw):
        left = re.split(r"[.!?\n,;]", raw[max(0, m.start() - 60):m.start()])[-1]
        right = re.split(r"[.!?\n,;]", raw[m.end():m.end() + 60])[0]
        if PAY_WORDS.search(left) or PAY_WORDS.search(right):
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[salary removed]"}))
    return hits


def exact_dates(raw):
    births = {(s, e) for s, e, _ in birth_dates(raw)}
    return [(m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[date removed]"})
            for m in EXACT_DATE.finditer(raw) if (m.start(), m.end()) not in births]


def detect(raw, policy=None):
    """Every always-on detection, plus the ones the policy says to remove."""
    policy = policy or Policy()
    hits = credentials(raw) + more_secrets(raw) + webhooks(raw) + usernames(raw) + birth_dates(raw) + more_contacts(raw) \
        + confident_names(raw)
    if policy.salary == "remove":
        hits += salaries(raw)
    if policy.exact_dates == "remove":
        hits += exact_dates(raw)
    # Ages: removed if the policy says so; otherwise used only to replace a model edit on an age.
    hits += [(a, b, {**ed, "override_only": policy.age != "remove"}) for a, b, ed in ages(raw)]
    return hits


# ---------- added after the unseen-data test (U01-U15) ----------

PHONE_CONTEXT = re.compile(r"(?i)\b(?:call|phone|tel|t|m|mobile|cell|cp|landline|whatsapp|viber|telegram|signal|"
                           r"sms|text|fax|number|no|contact|reach)\b\.?:?\s*$")
INTL_PHONE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[\s.-]?\(?\d{1,4}\)?){2,5}(?![\w])")
LANDLINE = re.compile(r"(?<![\w(])\(0\d{1,3}\)\s?\d{3,4}[\s.-]?\d{3,4}(?![\w])"
                      r"|(?<![\w.+-])0[2-9]\d?[ -]\d{3,4}[ -]\d{4}(?![\w-])")
LABELED_NUMBER = re.compile(r"(?<![\w.-])\d[\d\s().-]{6,18}\d(?![\w-])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?\b")
ACCOUNT_LABEL = re.compile(r"(?i)\b(?:account|acct|a/c|bank account|account number|account no)\b\.?\s*(?:number|no\.?|#)?"
                           r"[ \t]*(?:is|:)?[ \t]*(?P<v>\d[\d -]{5,22}\d)\b")
ENV_SECRET = re.compile(r"\b[A-Za-z0-9_]*(?:SECRET|PASSWORD|PASSWD|TOKEN|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|"
                        r"secret|password|token|api_?key|access_?key)[A-Za-z0-9_]*[ \t]*[=:][ \t]*[\"']?(?P<v>[^\s\"',;]{6,})")
CONN_STRING = re.compile(r"\b[a-z][a-z0-9+.-]{1,15}://(?P<u>[^:/\s@]+):(?P<p>[^@/\s]+)@")
URL_EMAIL = re.compile(r"[\w.+-]+%40[\w-]+(?:\.[\w-]+)+")
URL_PARAM = re.compile(r"(?i)[?&](?:email|e-mail|user|username|name|first_?name|last_?name|phone|mobile|uid|login)"
                       r"=(?P<v>[^&#\s]+)")
PROFILE_URL = re.compile(r"(?i)\b(?:www\.)?(?:linkedin\.com/in|facebook\.com|fb\.com|instagram\.com|twitter\.com|x\.com|"
                         r"github\.com|tiktok\.com/@?|t\.me)/(?P<v>[A-Za-z0-9_.@-]{3,})")
MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
GPS = re.compile(r"(?<![\d.])-?\d{1,2}\.\d{3,}\s*,\s*-?\d{1,3}\.\d{3,}(?![\d.])")

# Lowercase names are common after Filipino honorifics ("kuya ben"); after other titles a
# lowercase word is usually not a name ("nurse station"), so those need a capital letter.
HONORIFIC_LOOSE = r"(?:kuya|ate|tito|tita|lola|lolo|ma'?am|maam|sir)"
HONORIFIC_STRICT = r"(?:madam|mr|mrs|ms|miss|mx|dr|dra|engr|atty|prof|coach|chef|nurse|teacher|officer|captain|sgt)"
CAP_WORD = r"(?:[A-Z][a-z'’-]+|[A-Z]{2,})"
HONORIFIC_NAME = re.compile(rf"(?i:\b{HONORIFIC_LOOSE})\.?\s+(?P<v>(?:{CAP_WORD}|[a-z]{{3,}})(?:\s+{CAP_WORD})?)\b"
                            rf"|(?i:\b{HONORIFIC_STRICT})\.?\s+(?P<w>{CAP_WORD}(?:\s+{CAP_WORD})?)\b")
ROLE_NAME = re.compile(r"\b(?:[Mm]y|[Oo]ur|[Tt]he|MY|OUR|THE)\s+(?:(?:team|shift|floor|store|branch|area|night|day)\s+)?"
                       r"(?:manager|supervisor|boss|lead|director|coworker|colleague|teammate|head|foreman|"
                       r"agent|dispatcher|trainer|coordinator)\s+(?P<v>[A-Z][a-z'’-]{2,}(?:\s+[A-Z][a-z'’-]{2,})?)\b")
NOT_NAME = set("""the a an and or but so if is was are were will would can could has had have of to in on at for with
from by about as it this that these those there here who what when where why how all any each every some no not
team floor store branch office shift group department everyone nobody someone said says told asked please thank
thanks yes yeah okay again also just even still never always really very kept keeps came went gave took did does
dont didnt cant wont isnt wasnt sorry good great sure right wrong please kindly maybe
lunch breakfast dinner food rice snacks meal meals out alone together already too everything something nothing
quickly fast slowly late early more less much""".split())


def _iban_ok(s):
    s = s.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    moved = s[4:] + s[:4]
    digits = "".join(str(int(ch, 36)) for ch in moved)
    return int(digits) % 97 == 1


LABELED_ID = re.compile(r"(?i)\b(?:employee|staff|member|badge|customer|client|patient|student|account|policy|"
                        r"case|reference|ref)\s+(?:id|no\.?|number|#|code)\s*(?:is|:)?\s*"
                        r"(?P<v>[A-Z0-9][A-Z0-9-]{3,}[A-Z0-9])\b")
# Philippine government numbers have fixed shapes: TIN, SSS, PhilHealth, Pag-IBIG (HDMF), UMID.
PH_GOV_ID = re.compile(r"(?<![\d-])(?:\d{3}-\d{3}-\d{3}(?:-\d{3,5})?|\d{2}-\d{7}-\d|\d{2}-\d{9}-\d|\d{4}-\d{4}-\d{4}"
                       r"|CRN-\d{4}-\d{7}-\d)(?![\d-])")
CODE_AFTER_LABEL = re.compile(r"(?i:\b(?:request|ticket|claim|case|order|form|reference|ref|application|"
                              r"booking|reservation|invoice)\s*(?:id|no\.?|number|#)?\s*(?::|is)?\s*)"
                              r"(?P<v>[A-Z]{1,4}-\d{3,}[A-Z0-9-]*|[A-Z]{2,4}\d{4,})\b")
OBFUSCATED_EMAIL = re.compile(r"(?i)\b(?P<v>[a-z0-9._-]+(?:\s+dot\s+[a-z0-9_-]+)*\s*(?:\(at\)|\[at\]|\sat\s)\s*"
                              r"[a-z0-9-]+(?:\s*(?:\(dot\)|\[dot\]|\sdot\s)\s*[a-z]{2,})+)\b")


def more_contacts(raw):
    hits = []
    for m in INTL_PHONE.finditer(raw):
        if 8 <= len(re.sub(r"\D", "", m.group(0))) <= 15:
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[phone removed]"}))
    for m in LANDLINE.finditer(raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[phone removed]"}))
    for m in LABELED_NUMBER.finditer(raw):        # any long number right after "call", "tel:", "landline"...
        digits = re.sub(r"\D", "", m.group(0))
        if 7 <= len(digits) <= 15 and PHONE_CONTEXT.search(raw[max(0, m.start() - 25):m.start()]):
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[phone removed]"}))
    for m in IBAN.finditer(raw):
        if _iban_ok(m.group(0)):
            hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[account removed]"}))
    for m in LABELED_ID.finditer(raw):
        if re.search(r"\d", m.group("v")):
            hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[ID removed]"}))
    for m in PH_GOV_ID.finditer(raw):           # TIN 123-456-789-000, SSS 34-5678901-2
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[ID removed]"}))
    for m in CODE_AFTER_LABEL.finditer(raw):    # "request LV-80214", "ticket TK88213"
        hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[ID removed]"}))
    for m in OBFUSCATED_EMAIL.finditer(raw):    # "ana at example dot com"
        hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[email removed]"}))
    for m in ACCOUNT_LABEL.finditer(raw):
        hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[account removed]"}))
    for m in URL_EMAIL.finditer(raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[email removed]"}))
    for m in URL_PARAM.finditer(raw):
        hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[username removed]"}))
    for m in PROFILE_URL.finditer(raw):
        hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": m.group("v"), "to": "[username removed]"}))
    for m in MAC.finditer(raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[device removed]"}))
    for m in GPS.finditer(raw):
        hits.append((m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[location removed]"}))
    return hits


def more_secrets(raw):
    hits = []
    for m in ENV_SECRET.finditer(raw):
        v = m.group("v")
        if not v.startswith("[") and _looks_secret(v):
            hits.append((m.start("v"), m.end("v"), {"kind": "contact", "from": v, "to": "[secret removed]"}))
    for m in CONN_STRING.finditer(raw):
        hits.append((m.start("u"), m.end("u"), {"kind": "contact", "from": m.group("u"), "to": "[username removed]"}))
        hits.append((m.start("p"), m.end("p"), {"kind": "contact", "from": m.group("p"), "to": "[secret removed]"}))
    return hits


AGE = re.compile(r"(?i)\b(?:aged?|age:|I'?m|I am)\s*(?P<a>\d{2})\b(?![\d:%.,]\d)(?!\s*(?:%|percent|hours?|mins?|minutes?|days?|weeks?|months?|am|pm|km|kg))"
                 r"|\b(?P<b>\d{1,3})[- ]?(?:years?|yrs?)[- ]old\b"
                 r"|(?<=[a-z]),\s(?P<c>\d{2})(?=,|\s+(?:years?|yrs?)\b)")
WEBHOOK = re.compile(r"https?://(?:hooks\.slack\.com/(?:services|workflows)/[A-Za-z0-9/_-]+"
                     r"|(?:discord(?:app)?\.com)/api/webhooks/[A-Za-z0-9/_-]+"
                     r"|[\w.-]+\.webhook\.office\.com/[\w/@.-]+)")
GREETING = re.compile(r"(?:^|(?<=[\n.!?]\s)|(?<=\n))(?:Hi|Hello|Hey|Dear|Good (?:morning|afternoon|evening)),?\s+"
                      r"(?P<v>[A-Z][a-z'’-]{2,})\b")
SELF_NAME = re.compile(r"(?i:\bmy name(?:'s| is)|\bako si|\bpangalan ko(?: ay)?|\bname:)\s+"
                       r"(?P<v>(?:[A-Z][a-z'’-]+|[a-z]{3,})(?:\s+(?:[A-Z][a-z'’-]+|dela|de|del|van|von)){0,3})")
NOT_GREETED = {"Team", "All", "Everyone", "There", "Guys", "Folks", "Support", "Sir", "Madam", "Maam", "Hr", "Admin", "Again"}


def ages(raw):
    hits = []
    for m in AGE.finditer(raw):
        g = next(k for k in "abc" if m.group(k))
        start = m.start() if g == "b" else m.start(g)     # "I'm 26" -> "I'm [age removed]"
        end = m.end()
        hits.append((start, end, {"kind": "contact", "from": raw[start:end], "to": "[age removed]"}))
    return hits


def webhooks(raw):
    return [(m.start(), m.end(), {"kind": "contact", "from": m.group(0), "to": "[secret removed]"}) for m in WEBHOOK.finditer(raw)]


def confident_names(raw):
    """Names rules can be sure of: after an honorific or title ("kuya ben", "MS. GRACE TAN",
    "Dr. Reyes") or right after a role ("my manager Arnel"). Replaced with "someone", or deleted
    after a role so "my manager Arnel" reads "my manager"."""
    hits = []
    for m in HONORIFIC_NAME.finditer(raw):
        g = "v" if m.group("v") else "w"
        if m.group(g).split()[0].lower().strip("'’") in NOT_NAME:
            continue
        s, e = m.start(), m.end(g)
        word = "SOMEONE" if raw[s:e].isupper() else "someone"
        if s == 0 or re.search(r"[.!?\n]\s*$", raw[:s]):
            word = word[:1].upper() + word[1:]
        hits.append((s, e, {"kind": "name", "from": raw[s:e], "to": word, "rule": "honorific"}))
    for m in ROLE_NAME.finditer(raw):
        if m.group("v").split()[0].lower() in NOT_NAME:
            continue
        hits.append((m.start("v"), m.end("v"), {"kind": "name", "from": m.group("v"), "to": "", "rule": "role"}))
    for m in SELF_NAME.finditer(raw):         # "my name is Daniel Reyes", "ako si jomar"
        if m.group("v").split()[0].lower() not in NOT_NAME:
            hits.append((m.start("v"), m.end("v"), {"kind": "name", "from": m.group("v"), "to": "[name withheld]",
                                                     "rule": "self"}))
    for m in GREETING.finditer(raw):          # "Hi Sam," "Dear Ana"
        if m.group("v") not in NOT_GREETED and m.group("v").lower() not in NOT_NAME:
            hits.append((m.start("v"), m.end("v"), {"kind": "name", "from": m.group("v"), "to": "", "rule": "greeting"}))
    return hits
