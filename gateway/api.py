"""The Privacy Gateway HTTP API (FastAPI).

    uvicorn gateway.api:app --host 127.0.0.1 --port 8800

Endpoints (Phase 1 and 2): POST /api/v1/sanitize, GET /health, GET /ready.
"""

import hashlib
import hmac
import json
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Security
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import ValidationError

from .config import Settings
from .engines import EngineUnavailable, build_engine
from .logs import log_event
from .orchestrator import InputError, sanitize
from .policies import load_organizations, load_policies, resolve_policy
from .schemas import SanitizeRequest


API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False,
                              description="Your API key. Authorization: Bearer <key> also works.")
EXAMPLE = {
    "request_id": "req_123", "source": "customer_support", "policy_id": "support_default",
    "data": {"customer_name": "John Smith", "email": "john@example.com",
             "message": "John reported that his account was compromised."},
    "options": {"preserve_structure": True, "return_detection_metadata": False},
}


def _inline_schema(model):
    """The request schema with nested models inlined, for the docs page."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(dict(defs[node["$ref"].split("/")[-1]]))
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node
    return walk(schema)


def error(status, code, message, request_id=None):
    body = {"status": "blocked" if status in (422, 503) else "error", "error": {"code": code, "message": message}}
    if request_id:
        body["request_id"] = request_id
    return JSONResponse(body, status_code=status)


def create_app(settings=None, engine=None, policies=None, keys=None, start_engine=True):
    settings = settings or Settings()
    settings.check()
    state = {"engine": engine, "policies": policies, "keys": keys, "engine_error": None}

    @asynccontextmanager
    async def lifespan(app):
        if state["policies"] is None:
            state["policies"] = load_policies(settings.policies_dir)       # invalid policy: refuse to start
        if state["keys"] is None:
            state["keys"] = load_organizations(settings.orgs_file, state["policies"])
        if state["engine"] is None:
            state["engine"] = build_engine(settings)
        if start_engine:
            try:
                await run_in_threadpool(state["engine"].start)
            except Exception as err:   # stay up but not ready; every request fails closed
                state["engine_error"] = f"{type(err).__name__}"
                log_event("engine_start_failed", engine=state["engine"].name, error_type=type(err).__name__)
        log_event("gateway_started", engine=state["engine"].name)
        yield

    app = FastAPI(title="Privacy Gateway", version="1.0.0", lifespan=lifespan,
                  docs_url="/docs", redoc_url=None)
    app.state.gateway = state

    def authenticate(request):
        presented = request.headers.get("x-api-key") or ""
        auth = request.headers.get("authorization", "")
        if not presented and auth.lower().startswith("bearer "):
            presented = auth[7:].strip()
        if not presented:
            return None
        digest = hashlib.sha256(presented.encode()).hexdigest()
        match = None
        for k in state["keys"]:
            if hmac.compare_digest(digest, k.sha256):
                match = k
        return match

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/ready")
    async def ready():
        problems = []
        if not state["policies"]:
            problems.append("policies not loaded")
        if state["keys"] is None:
            problems.append("organizations not loaded")
        if state["engine"] is None:
            problems.append("engine not configured")
        else:
            ok, detail = state["engine"].health_check()
            if not ok:
                problems.append(f"engine: {detail}")
        if problems:
            return JSONResponse({"status": "not_ready", "problems": problems}, status_code=503)
        return {"status": "ready", "engine": state["engine"].name, "policies": sorted(state["policies"])}

    @app.post("/api/v1/sanitize", summary="Sanitize text or JSON under a policy",
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
                  "schema": _inline_schema(SanitizeRequest), "example": EXAMPLE}}}})
    async def sanitize_endpoint(request: Request, _key: str = Security(API_KEY_HEADER)):
        # The body is read by hand (size limit before parsing); the declarations above only
        # describe it for the docs page. Authentication is checked below, not by the dependency.
        rid_header = request.headers.get("x-request-id")
        key = authenticate(request)
        if key is None:
            log_event("auth_failed", path="/api/v1/sanitize", http_status=401)
            return error(401, "unauthorized", "a valid API key is required (X-API-Key or Authorization: Bearer)")
        body = await request.body()
        if len(body) > settings.max_body_bytes:
            log_event("rejected", org_id=key.org_id, key_id=key.key_id, http_status=413, reason_codes=["body_too_large"])
            return error(413, "payload_too_large",
                         f"request body is {len(body):,} bytes; the limit is {settings.max_body_bytes:,}. Nothing was processed.")
        try:
            req = SanitizeRequest.model_validate(json.loads(body))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return error(400, "invalid_json", "the request body is not valid JSON")
        except ValidationError as err:
            fields = [".".join(str(x) for x in e["loc"]) or "body" for e in err.errors()]
            return error(400, "invalid_request", f"invalid or missing fields: {', '.join(fields)}")
        request_id = req.request_id or rid_header or f"req_{uuid.uuid4().hex[:16]}"
        try:
            policy = resolve_policy(key, req.policy_id, state["policies"])
        except PermissionError as err:
            log_event("forbidden", request_id=request_id, org_id=key.org_id, key_id=key.key_id,
                      policy_id=req.policy_id, http_status=403)
            return error(403, "policy_not_authorized", str(err), request_id)
        engine = state["engine"]
        ok, _ = engine.health_check()
        if not ok:
            log_event("blocked", request_id=request_id, org_id=key.org_id, policy_id=policy.policy_id,
                      http_status=503, reason_codes=["engine_unavailable"])
            return error(503, "engine_unavailable", "the privacy engine is not available; nothing was processed or forwarded",
                         request_id)
        try:
            outcome = await run_in_threadpool(sanitize, engine, policy, req.data, settings,
                                              req.options.preserve_structure)
        except InputError as err:
            log_event("rejected", request_id=request_id, org_id=key.org_id, http_status=413, reason_codes=["input_limit"])
            return error(413, "input_too_large", f"{err}. Nothing was processed.", request_id)
        except EngineUnavailable:
            log_event("blocked", request_id=request_id, org_id=key.org_id, http_status=503, reason_codes=["engine_unavailable"])
            return error(503, "engine_unavailable", "the privacy engine is not available; nothing was processed or forwarded",
                         request_id)
        except Exception as err:     # never leak internals, never pass data through
            log_event("error", request_id=request_id, org_id=key.org_id, http_status=500, error_type=type(err).__name__)
            return error(500, "processing_error", "sanitization failed; nothing was forwarded", request_id)

        unchecked = sum(1 for c in outcome.chunks if c["status"] in ("failed", "truncated", "unreadable"))
        body = {
            "request_id": request_id,
            "status": outcome.status,
            "sanitized_data": outcome.sanitized,
            "forwardable": outcome.forwardable,
            "summary": {"entities_detected": outcome.entities_detected,
                        "entities_redacted": outcome.entities_redacted, "warnings": len(outcome.warnings)},
            "reasons": outcome.reasons,
            "warnings": outcome.warnings,
            "processing": {"engine": engine.name, "policy_id": policy.policy_id, "policy_version": policy.version,
                           "chunks": len(outcome.chunks), "chunks_unchecked": unchecked,
                           "duration_ms": round(outcome.total_ms)},
        }
        if req.options.return_detection_metadata:
            body["detections"] = outcome.detections
            body["chunks"] = outcome.chunks
        log_event("sanitized", request_id=request_id, org_id=key.org_id, key_id=key.key_id,
                  application=key.application, source=req.source, policy_id=policy.policy_id,
                  policy_version=policy.version, status=outcome.status,
                  reason_codes=[r["code"] for r in outcome.reasons], warning_codes=[w["code"] for w in outcome.warnings],
                  entities_detected=outcome.entities_detected, entities_redacted=outcome.entities_redacted,
                  chunks=len(outcome.chunks), chunks_unchecked=unchecked, engine=engine.name,
                  engine_ms=round(outcome.engine_ms), total_ms=round(outcome.total_ms))
        status_code = 422 if outcome.status == "blocked" else 200
        return JSONResponse(body, status_code=status_code, headers={"X-Request-ID": request_id})

    return app


def __getattr__(name):
    # `uvicorn gateway.api:app` builds the app on first access, so importing this module in
    # tests does not load the model.
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
