"""Pipeline state schema: TypedDict + Pydantic payloads.

Kept deliberately free of third-party deps beyond Pydantic so every other
module can import from here without pulling LangChain.
"""

from __future__ import annotations

from typing import Literal, TypedDict

from pydantic import BaseModel, Field

Tier = Literal["lite", "pro", "max"]
Engine = Literal["agy", "api"]
Role = Literal["targeting", "vision"]
TranscriptSource = Literal["captions", "whisper", "none"]
VideoKind = Literal["visual", "audio", "mixed"]
RecommendedForm = Literal["skill", "rule", "tip", "note", "discard"]


def focus_line(focus: str | None) -> str:
    """Prompt line for --focus, empty when the run has none."""
    return f"The reader wants to learn about: {focus}. Give that the most detail in visual and fused.\n" if focus else ""


class Target(BaseModel):
    """One visual timestamp worth extracting a frame for."""

    t: float = Field(ge=0.0, description="Timestamp in seconds from start")
    why: str = Field(min_length=1, description="Why this moment needs a frame")


class TargetList(BaseModel):
    targets: list[Target] = Field(default_factory=list)


class FrameRef(BaseModel):
    t: float = Field(ge=0.0)
    image_path: str
    transcript_window: str


class FusedBlock(BaseModel):
    t: float = Field(ge=0.0)
    audio: str
    visual: str | None = None
    fused: str


class VisionInput(BaseModel):
    """Single call input for ``model_client.invoke_vision``.

    Exactly one of ``image_b64`` or ``video_path`` should be set for a media
    attachment; omit both for text-only. ``video_path`` is Gemini-only; the
    adapter raises for Claude/Ollama.
    """

    text: str
    image_b64: str | None = None
    video_path: str | None = None


class PipelineState(TypedDict, total=False):
    # --- Inputs ---
    url: str
    video_id: str
    tier: Tier
    offline: bool
    model_override: str | None
    force_short: bool
    fresh: bool
    notes_only: bool
    keep_video: bool
    engine: Engine
    focus: str | None

    # --- Populated during run ---
    cache_dir: str
    title: str | None
    uploader: str | None
    description: str | None
    duration_s: float | None
    is_short_video: bool
    video_path: str | None
    captions_path: str | None
    transcript: str | None
    transcript_source: TranscriptSource
    targets: list[Target]
    frames: list[FrameRef]
    fused_blocks: list[FusedBlock]
    final_md_path: str | None

    # --- Classification (set by probe_kind + classify nodes) ---
    video_kind: VideoKind
    video_kind_confidence: float
    video_kind_reason: str
    recommended_form: RecommendedForm
    recommended_form_reason: str

    # --- Audit trail ---
    targeting_model_id: str
    vision_model_id: str
    probe_model_id: str
    error: str | None
