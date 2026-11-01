"""Settings from the environment. Every value has a safe default for local development; production
must set GATEWAY_ENV=production, which refuses the mock engine."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _int(name, default):
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("GATEWAY_ENV", "development"))
    engine: str = field(default_factory=lambda: os.environ.get("GATEWAY_ENGINE", "local_mlx"))
    adapter_path: str = field(default_factory=lambda: os.environ.get("GATEWAY_ADAPTER_PATH", str(ROOT / "adapters_best")))
    max_tokens: int = field(default_factory=lambda: _int("GATEWAY_MAX_TOKENS", 600))
    policies_dir: str = field(default_factory=lambda: os.environ.get("GATEWAY_POLICIES_DIR", str(ROOT / "config" / "policies")))
    orgs_file: str = field(default_factory=lambda: os.environ.get("GATEWAY_ORGS_FILE", str(ROOT / "config" / "organizations.json")))
    max_input_chars: int = field(default_factory=lambda: _int("GATEWAY_MAX_INPUT_CHARS", 100_000))
    max_body_bytes: int = field(default_factory=lambda: _int("GATEWAY_MAX_BODY_BYTES", 1_000_000))
    max_fields: int = field(default_factory=lambda: _int("GATEWAY_MAX_FIELDS", 500))
    max_depth: int = field(default_factory=lambda: _int("GATEWAY_MAX_DEPTH", 8))
    max_seconds: int = field(default_factory=lambda: _int("GATEWAY_MAX_SECONDS", 120))

    def check(self):
        if self.env == "production" and self.engine == "mock":
            raise RuntimeError("GATEWAY_ENGINE=mock is not allowed when GATEWAY_ENV=production")
