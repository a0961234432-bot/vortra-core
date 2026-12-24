"""Explicit exceptions and structured warnings for vortra-core."""

from __future__ import annotations

from dataclasses import dataclass


class VortraCoreError(Exception):
    """Base exception for all vortra-core errors."""


class PhysicsValidationError(VortraCoreError):
    """Raised when input parameters violate physical or numerical validity (NaN/Inf/non-positive)."""


class PhysicsDomainError(VortraCoreError):
    """Raised when an intermediate calculation leaves the valid mathematical/physical domain."""


class MissingFidelityDataError(VortraCoreError):
    """Raised when L2 or L3 fidelity is requested without the required experimental/CAE dataset."""


class AppendOnlyViolationError(VortraCoreError):
    """Raised when an append-only calibration log operation attempts mutation or duplication."""


@dataclass(slots=True)
class PhysicsWarning:
    """Base structured warning emitted in SolveBundle.warnings."""

    code: str = ""
    message: str = ""
    subsystem: str = ""
    parameter: str = ""
    value: float | None = None
    bounds: tuple[float, float] | None = None
    bibkey: str = ""


@dataclass(slots=True)
class ExtrapolationWarning(PhysicsWarning):
    """Emitted when an input falls outside the registered validity bounds of an equation."""

    code: str = "EXTRAPOLATION_WARN"


@dataclass(slots=True)
class CalibrationDriftWarning(PhysicsWarning):
    """Emitted when dual-track calibration factor k_cal deviates by more than 15% from 1.0."""

    code: str = "CALIBRATION_DRIFT_WARN"
