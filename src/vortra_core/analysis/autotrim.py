"""Level 2 6-lever Auto-Trim engine (Slice 0 stub; full engine implemented in Worker 2)."""

from __future__ import annotations

from vortra_core.schema.autotrim import AutoTrimRequest, AutoTrimResult

AUTOTRIM_LEVER_WHITELIST: tuple[str, ...] = (
    "wing.span_m",
    "wing.aspect_ratio",
    "wing.x_spar_m",
    "tail.volume_h",
    "structure.spar_od_m",
    "structure.spar_thickness_m",
)

AUTOTRIM_LEVER_UNITS: dict[str, str] = {
    "wing.span_m": "m",
    "wing.aspect_ratio": "-",
    "wing.x_spar_m": "m",
    "tail.volume_h": "-",
    "structure.spar_od_m": "m",
    "structure.spar_thickness_m": "m",
}


def auto_trim(request: AutoTrimRequest) -> AutoTrimResult:
    """Optimize whitelisted geometry/structural levers to satisfy all hard redlines."""
    raise NotImplementedError("Implemented in Worker 2")
