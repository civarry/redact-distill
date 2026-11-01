"""The contract between the gateway and a detection engine.

An engine analyzes one text and returns a redact.pipeline.Report: every detection with its exact
span, entity ids from the document registry, per-chunk processing status, and validation. The
gateway never sees model details; it decides what to do with each detection under the policy.

Two levels of pluggability:
- PrivacyEngine: replace the whole detection stack (for example a remote engine service).
- The model inside the bundled pipeline: any object with run(text, max_tokens) ->
  (reply, finish_reason) works, so an MLX, CUDA or CPU backend is a small adapter.
"""

from abc import ABC, abstractmethod


class EngineUnavailable(RuntimeError):
    """The engine cannot process requests right now. The gateway must fail closed."""


class PrivacyEngine(ABC):
    name = "abstract"

    @abstractmethod
    def start(self):
        """Load models or connect. Raise on failure."""

    @abstractmethod
    def analyze(self, text, rules_policy, seed_items=None, deadline=None):
        """Return a redact.pipeline.Report for text. Raise EngineUnavailable if it can't run."""

    @abstractmethod
    def health_check(self):
        """(ok: bool, detail: str). ok only if analyze() would work now."""

    def capabilities(self):
        return {"engine": self.name, "structured_data": True, "chunking": True,
                "entity_registry": True, "reversible_tokens": False}
