from .base import EngineUnavailable, PrivacyEngine
from .pipeline_engine import LocalMLXEngine, MockEngine


def build_engine(settings):
    """Pick the engine named by GATEWAY_ENGINE."""
    if settings.engine == "local_mlx":
        return LocalMLXEngine(settings.adapter_path, settings.max_tokens)
    if settings.engine == "mock":
        return MockEngine({"John Smith": "someone", "Jennifer Lee": "someone"})
    raise ValueError(f"unknown GATEWAY_ENGINE {settings.engine!r}: local_mlx or mock")


__all__ = ["EngineUnavailable", "PrivacyEngine", "LocalMLXEngine", "MockEngine", "build_engine"]
