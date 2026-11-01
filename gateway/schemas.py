"""Request and response shapes for the public API (version 1)."""

from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

ID = r"^[A-Za-z0-9_.:-]{1,100}$"


class SanitizeOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preserve_structure: bool = True
    return_detection_metadata: bool = False


class SanitizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: Optional[str] = Field(default=None, pattern=ID)
    source: str = Field(pattern=ID)
    policy_id: Optional[str] = Field(default=None, pattern=ID)
    data: Union[str, dict, list]
    options: SanitizeOptions = SanitizeOptions()


class Summary(BaseModel):
    entities_detected: int
    entities_redacted: int
    warnings: int


class Processing(BaseModel):
    engine: str
    policy_id: str
    policy_version: int
    chunks: int
    chunks_unchecked: int
    duration_ms: int


class SanitizeResponse(BaseModel):
    request_id: str
    status: Literal["completed", "needs_review", "blocked"]
    sanitized_data: Optional[Any] = None
    forwardable: bool
    summary: Summary
    reasons: list = []
    warnings: list = []
    processing: Processing
    detections: Optional[list] = None
