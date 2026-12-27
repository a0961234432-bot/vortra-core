"""Schemas for L2 Auto-Trim optimization requests, diffs, bottlenecks, and results."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vortra_core.exceptions import PhysicsValidationError
from vortra_core.schema.aircraft import AircraftSpec
from vortra_core.schema.results import SolveBundle

_AUTOTRIM_WHITELIST: tuple[str, ...] = (
    "wing.span_m",
    "wing.aspect_ratio",
    "wing.x_spar_m",
    "tail.volume_h",
    "structure.spar_od_m",
    "structure.spar_thickness_m",
)

MAX_AUTOTRIM_EVALS: int = 5000
MAX_AUTOTRIM_TIMEOUT_S: float = 60.0


class _AutoTrimBase(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class AutoTrimRequest(_AutoTrimBase):
    spec: AircraftSpec
    caliber: Literal["limit", "bom"] = "limit"
    locked_vars: list[str] = Field(default_factory=list)
    allow_override_measured: bool = False
    max_evals: int = 480
    timeout_s: float = 10.0

    @model_validator(mode="after")
    def _validate_request(self) -> AutoTrimRequest:
        if self.caliber == "bom" and not self.spec.bom_items:
            raise PhysicsValidationError(
                "Auto-Trim with caliber='bom' requires non-empty spec.bom_items"
            )
        if (
            isinstance(self.max_evals, bool)
            or self.max_evals < 1
            or self.max_evals > MAX_AUTOTRIM_EVALS
        ):
            raise PhysicsValidationError(
                f"AutoTrimRequest.max_evals must be in [1, {MAX_AUTOTRIM_EVALS}], got {self.max_evals}"
            )
        if (
            isinstance(self.timeout_s, bool)
            or not math.isfinite(self.timeout_s)
            or self.timeout_s <= 0.0
            or self.timeout_s > MAX_AUTOTRIM_TIMEOUT_S
        ):
            raise PhysicsValidationError(
                f"AutoTrimRequest.timeout_s must be finite and in (0, {MAX_AUTOTRIM_TIMEOUT_S}], got {self.timeout_s}"
            )
        allowed = set(_AUTOTRIM_WHITELIST)
        for field_path in self.locked_vars:
            if field_path not in allowed:
                raise PhysicsValidationError(
                    f"locked_vars contains unknown or non-autotrimmable field '{field_path}'; "
                    f"allowed whitelist: {_AUTOTRIM_WHITELIST}"
                )
        return self


class SpecFieldDiff(_AutoTrimBase):
    field: str
    before: float
    after: float
    unit: str
    delta_pct: float
    overrode_measured: bool = False


class BottleneckAttribution(_AutoTrimBase):
    redline_a: str
    redline_b: str | None = None
    severity: float
    conflicting_levers: list[str] = Field(default_factory=list)
    unlock_guidance: str


class AutoTrimResult(_AutoTrimBase):
    status: Literal["exact", "approximate", "solver_diverged"]
    reason_code: Literal[
        "converged",
        "already_feasible",
        "infeasible",
        "budget_exhausted",
        "diverged",
    ]
    spec: AircraftSpec
    auto_sized_fields: list[str] = Field(default_factory=list)
    diffs: list[SpecFieldDiff] = Field(default_factory=list)
    before_bundle: SolveBundle
    after_bundle: SolveBundle
    bottlenecks: list[BottleneckAttribution] = Field(default_factory=list)
    evals_used: int
    elapsed_s: float
    message: str
