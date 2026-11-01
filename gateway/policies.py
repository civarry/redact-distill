"""Organization privacy policies (JSON files in GATEWAY_POLICIES_DIR) and who may use them.

A policy says, per category of detection, what happens to it:

    keep       left as written (allowed only for low-risk categories)
    natural    the engine's minimal edit ("my manager John" -> "my manager", "11 years" -> "many years")
    redact     a fixed placeholder: [PERSON], [EMAIL]
    tokenize   a placeholder numbered per distinct value within the request: [PERSON_001]
               (not reversible in this version: no mapping is stored)

Fields can be declared ("customer_name": "PERSON"): the whole value is that category, and its
mentions elsewhere in the request get the same treatment. "rules_only" fields (stack traces,
error messages) are checked by the deterministic detectors only, so the model never rewrites
technical text.

Policies are loaded and checked at startup; an invalid policy stops the gateway from starting.
"""

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path

from redact.policy import Policy as RulesPolicy

CATEGORIES = ["PERSON", "LOCATION", "DETAIL", "EMAIL", "PHONE", "ID", "CARD", "SECRET", "IP", "ADDRESS",
              "USERNAME", "DOB", "SALARY", "DATE", "PROFANITY"]
ACTIONS = {"keep", "natural", "redact", "tokenize"}
# These identify or endanger a person directly; no policy may let them through.
NEVER_KEEP = {"SECRET", "CARD", "DOB", "USERNAME", "EMAIL", "PHONE", "ID", "IP", "ADDRESS"}
REVIEW_TRIGGERS = {"combination", "likely_name", "large_edit", "possible_name", "special_category"}


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class GatewayPolicy:
    policy_id: str
    version: int
    description: str
    strictness: int
    actions: dict
    default_action: str
    fields: dict
    rules: RulesPolicy
    on_review: str
    review_triggers: frozenset
    forwarding_allowed: bool
    manual_review_required: bool

    def action_for(self, category):
        return self.actions.get(category, self.default_action)

    def field_rule(self, path):
        """Declared category or "rules_only" for a field path ("ticket.customer_name"), or None.
        Patterns match the full path or its last key."""
        last = path.rsplit(".", 1)[-1]
        for pattern, rule in self.fields.items():
            if fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(last, pattern):
                return rule
        return None

    def summary(self):
        return {"policy_id": self.policy_id, "version": self.version, "strictness": self.strictness}


def parse_policy(obj, source="policy"):
    def need(key, kind):
        if key not in obj or not isinstance(obj[key], kind):
            raise PolicyError(f"{source}: '{key}' is required ({kind.__name__})")
        return obj[key]

    pid = need("policy_id", str)
    actions = need("categories", dict)
    for cat, act in actions.items():
        if cat not in CATEGORIES:
            raise PolicyError(f"{source}: unknown category {cat!r}")
        if act not in ACTIONS:
            raise PolicyError(f"{source}: unknown action {act!r} for {cat}")
        if cat in NEVER_KEEP and act in ("keep", "natural"):
            raise PolicyError(f"{source}: {cat} must be redact or tokenize, not {act!r}")
    default = obj.get("default_action", "redact")
    if default not in ("redact", "tokenize"):
        raise PolicyError(f"{source}: default_action must be redact or tokenize")
    fields = obj.get("fields", {})
    for pattern, rule in fields.items():
        if rule != "rules_only" and rule not in CATEGORIES:
            raise PolicyError(f"{source}: field {pattern!r} has unknown rule {rule!r}")
    rules = obj.get("engine_rules", {})
    for key, allowed in (("salary", {"remove", "warn"}), ("exact_dates", {"remove", "warn"})):
        if rules.get(key, "warn") not in allowed:
            raise PolicyError(f"{source}: engine_rules.{key} must be one of {sorted(allowed)}")
    on_review = obj.get("on_review", "hold")
    if on_review not in ("allow", "hold", "block"):
        raise PolicyError(f"{source}: on_review must be allow, hold or block")
    triggers = set(obj.get("review_triggers", ["combination", "likely_name", "large_edit"]))
    if triggers - REVIEW_TRIGGERS:
        raise PolicyError(f"{source}: unknown review triggers {sorted(triggers - REVIEW_TRIGGERS)}")
    return GatewayPolicy(
        policy_id=pid, version=int(obj.get("version", 1)), description=str(obj.get("description", "")),
        strictness=int(need("strictness", int)), actions=dict(actions), default_action=default,
        fields=dict(fields),
        rules=RulesPolicy(pid, salary=rules.get("salary", "remove"), exact_dates=rules.get("exact_dates", "warn")),
        on_review=on_review, review_triggers=frozenset(triggers),
        forwarding_allowed=bool(obj.get("forwarding", {}).get("allowed", False)),
        manual_review_required=bool(obj.get("manual_review_required", False)),
    )


def load_policies(directory):
    policies = {}
    for path in sorted(Path(directory).glob("*.json")):
        p = parse_policy(json.loads(path.read_text()), path.name)
        if p.policy_id in policies:
            raise PolicyError(f"duplicate policy_id {p.policy_id!r} in {path.name}")
        policies[p.policy_id] = p
    if not policies:
        raise PolicyError(f"no policies found in {directory}")
    return policies


@dataclass
class ApiKey:
    key_id: str
    org_id: str
    sha256: str
    application: str
    allowed_policies: list
    default_policy: str
    min_strictness: int = 0
    roles: list = field(default_factory=lambda: ["sanitize"])


def load_organizations(path, policies):
    """API keys (stored as SHA-256 hashes, never plaintext) and the policies each may use."""
    data = json.loads(Path(path).read_text())
    keys = []
    for org in data.get("organizations", []):
        for k in org.get("api_keys", []):
            key = ApiKey(key_id=k["key_id"], org_id=org["org_id"], sha256=k["sha256"].lower(),
                         application=k.get("application", ""), allowed_policies=list(k["allowed_policies"]),
                         default_policy=k["default_policy"], min_strictness=int(k.get("min_strictness", 0)),
                         roles=list(k.get("roles", ["sanitize"])))
            for pid in key.allowed_policies + [key.default_policy]:
                if pid not in policies:
                    raise PolicyError(f"key {key.key_id}: unknown policy {pid!r}")
                if policies[pid].strictness < key.min_strictness:
                    raise PolicyError(f"key {key.key_id}: policy {pid!r} is below the key's minimum strictness")
            if key.default_policy not in key.allowed_policies:
                raise PolicyError(f"key {key.key_id}: default policy must be in allowed_policies")
            keys.append(key)
    return keys


def resolve_policy(key, requested, policies):
    """The policy a request runs under. A client can pick only among the policies its key is
    authorized for, and never one below the key's minimum strictness."""
    pid = requested or key.default_policy
    if pid not in key.allowed_policies:
        raise PermissionError(f"policy {pid!r} is not authorized for this API key")
    policy = policies[pid]
    if policy.strictness < key.min_strictness:
        raise PermissionError(f"policy {pid!r} is less strict than this API key allows")
    return policy
