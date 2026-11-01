"""Engines built on the bundled pipeline (redact.pipeline), which works with any model object."""

import threading

from redact.pipeline import Config, clean

from .base import EngineUnavailable, PrivacyEngine


class PipelineEngine(PrivacyEngine):
    def __init__(self, model=None, max_tokens=600):
        self.model, self.max_tokens = model, max_tokens
        self._lock = threading.Lock()          # MLX models are not safe to call concurrently
        self._ready, self._detail = model is not None, "ready" if model is not None else "not started"

    def start(self):
        self._ready, self._detail = True, "ready"

    def analyze(self, text, rules_policy, seed_items=None, deadline=None):
        if not self._ready:
            raise EngineUnavailable(f"{self.name} engine is not ready: {self._detail}")
        cfg = Config(max_tokens=self.max_tokens, policy=rules_policy)
        with self._lock:
            return clean(self.model, text, cfg, seed_items=seed_items, deadline=deadline)

    def health_check(self):
        return self._ready, self._detail


class LocalMLXEngine(PipelineEngine):
    """The distilled Qwen3 0.6B on Apple Silicon (MLX). Runs natively on macOS, not in a Linux
    container: MLX needs Metal."""

    name = "local_mlx"

    def __init__(self, adapter_path, max_tokens=600):
        super().__init__(None, max_tokens)
        self.adapter_path = adapter_path

    def start(self):
        try:
            from run_model import Qwen
            model = Qwen(self.adapter_path, max_tokens=self.max_tokens)
            reply, finish = model.run("warm up", max_tokens=8)
        except Exception as err:
            self._ready, self._detail = False, f"model failed to load: {type(err).__name__}: {err}"
            raise EngineUnavailable(self._detail) from err
        self.model, self._ready, self._detail = model, True, "ready"


class MockEngine(PipelineEngine):
    """For tests and local wiring only (refused when GATEWAY_ENV=production). The real pipeline
    runs with a scripted model that removes the names it was given; rules run as usual."""

    name = "mock"

    def __init__(self, names=None, fail=False):
        self.names, self.fail = dict(names or {}), fail
        super().__init__(self, 600)

    def run(self, text, max_tokens=None):
        import json
        import re
        if self.fail:
            raise RuntimeError("mock model failure")
        taken, found = [], []
        for f in sorted(self.names, key=len, reverse=True):
            for m in re.finditer(rf"(?<!\w){re.escape(f)}(?!\w)", text):
                if not any(m.start() < b and a < m.end() for a, b in taken):
                    taken.append(m.span())
                    found.append((m.start(), {"kind": "name", "from": f, "to": self.names[f]}))
        return json.dumps({"edits": [e for _, e in sorted(found, key=lambda x: x[0])]}), "stop"
