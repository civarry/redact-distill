"""Structured JSON logs that cannot carry submission content.

Only allow-listed fields are written, and string values are length-limited, so a coding mistake
like log_event(..., text=data) drops the field instead of logging PII.
"""

import json
import logging
import sys
import time

ALLOWED = {"request_id", "org_id", "key_id", "application", "source", "policy_id", "policy_version",
           "status", "reason_codes", "warning_codes", "entities_detected", "entities_redacted", "chunks",
           "chunks_unchecked", "engine", "engine_ms", "total_ms", "http_status", "error_type", "fields",
           "input_chars", "path", "method"}
_log = logging.getLogger("gateway")
if not _log.handlers:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(logging.Formatter("%(message)s"))
    _log.addHandler(h)
    _log.setLevel(logging.INFO)
    _log.propagate = False


def _safe(v):
    if isinstance(v, str):
        return v[:80]
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_safe(x) for x in v][:20]
    return str(type(v).__name__)


def log_event(event, **fields):
    record = {"ts": round(time.time(), 3), "event": event}
    record.update({k: _safe(v) for k, v in fields.items() if k in ALLOWED})
    _log.info(json.dumps(record))
    return record
