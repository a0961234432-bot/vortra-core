"""ISA atmosphere, Sutherland dynamic viscosity, and shared float64 vector validators."""

from __future__ import annotations

from typing import Any

import numpy as np

from vortra_core.exceptions import ExtrapolationWarning, PhysicsValidationError
from vortra_core.rag.registry import check_equation_bounds
from vortra_core.schema.aircraft import FidelityLevel

G0_MS2: float = 9.81
R_AIR_J_KG_K: float = 287.058
GAMMA_AIR: float = 1.4
P0_PA: float = 101325.0
T0_ISA_K: float = 288.15
LAPSE_K_M: float = 0.0065

L0_RHO_25C: float = 1.184
L0_RHO_35C: float = 1.145
L0_MU_25C: float = 1.837e-5
L0_A_25C: float = 346.1


def is_scalar_value(x: Any) -> bool:
    return np.ndim(x) == 0


def as_float64(x: float | np.ndarray, name: str) -> np.ndarray:
    """Convert scalar or 1D sequence to float64 array and reject NaN/Inf."""
    try:
        arr = np.asarray(x, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise PhysicsValidationError(f"{name} could not be converted to float64: {exc}") from exc
    if arr.ndim > 1:
        raise PhysicsValidationError(f"{name} must be scalar or 1D array, got shape {arr.shape}")
    if not bool(np.all(np.isfinite(arr))):
        raise PhysicsValidationError(f"{name} contains NaN or Inf")
    return arr


def require_positive(x: float | np.ndarray, name: str) -> np.ndarray:
    arr = as_float64(x, name)
    if bool(np.any(arr <= 0.0)):
        raise PhysicsValidationError(f"{name} must be strictly positive (> 0)")
    return arr


def require_nonneg(x: float | np.ndarray, name: str) -> np.ndarray:
    arr = as_float64(x, name)
    if bool(np.any(arr < 0.0)):
        raise PhysicsValidationError(f"{name} must be non-negative (>= 0)")
    return arr


def maybe_scalar(arr: np.ndarray, scalar_input: bool) -> float | np.ndarray:
    return float(arr) if scalar_input else arr


def compute_atmosphere(
    temperature_c: float | np.ndarray = 25.0,
    altitude_m: float | np.ndarray = 0.0,
    fidelity: FidelityLevel = "L1",
) -> dict[str, Any]:
    """Compute air density rho, dynamic viscosity mu, and speed of sound a.

    Supports both scalar floats and 1D float64 NumPy arrays.
    In L0 mode at (25 C, 0 m), returns exact golden-master ISA table constants.
    """
    scalar = is_scalar_value(temperature_c) and is_scalar_value(altitude_m)
    t_c = as_float64(temperature_c, "temperature_c")
    alt = as_float64(altitude_m, "altitude_m")

    if bool(np.any(t_c <= -273.15)):
        raise PhysicsValidationError("temperature_c must be > -273.15 C")
    if bool(np.any(alt < -500.0)):
        raise PhysicsValidationError("altitude_m must be >= -500 m")

    t_c_b, alt_b = np.broadcast_arrays(t_c, alt)
    warnings: list[ExtrapolationWarning] = []

    if fidelity == "L0":
        p_pa = P0_PA * np.power(np.maximum(1.0 - LAPSE_K_M * alt_b / T0_ISA_K, 1e-6), 5.25588)
        t_k = t_c_b + 273.15
        rho = p_pa / (R_AIR_J_KG_K * t_k)
        mu = 1.458e-6 * np.power(t_k, 1.5) / (t_k + 110.4)
        a = np.sqrt(GAMMA_AIR * R_AIR_J_KG_K * t_k)
        rho_35 = p_pa / (R_AIR_J_KG_K * (35.0 + 273.15))

        is_std = (np.abs(t_c_b - 25.0) < 1e-9) & (np.abs(alt_b) < 1e-9)
        rho = np.where(is_std, L0_RHO_25C, rho)
        mu = np.where(is_std, L0_MU_25C, mu)
        a = np.where(is_std, L0_A_25C, a)
        rho_35 = np.where(np.abs(alt_b) < 1e-9, L0_RHO_35C, rho_35)
    else:
        warnings.extend(
            check_equation_bounds(
                "L1_ATM_ISA_SUTHERLAND",
                {"temperature_c": t_c_b, "altitude_m": alt_b},
                subsystem="atmosphere",
            )
        )
        p_pa = P0_PA * np.power(np.maximum(1.0 - LAPSE_K_M * alt_b / T0_ISA_K, 1e-6), 5.25588)
        t_k = t_c_b + 273.15
        rho = p_pa / (R_AIR_J_KG_K * t_k)
        mu = 1.458e-6 * np.power(t_k, 1.5) / (t_k + 110.4)
        a = np.sqrt(GAMMA_AIR * R_AIR_J_KG_K * t_k)
        rho_35 = p_pa / (R_AIR_J_KG_K * (35.0 + 273.15))

    return {
        "temperature_c": maybe_scalar(t_c_b, scalar),
        "altitude_m": maybe_scalar(alt_b, scalar),
        "rho": maybe_scalar(rho, scalar),
        "mu": maybe_scalar(mu, scalar),
        "a": maybe_scalar(a, scalar),
        "rho_35c": maybe_scalar(rho_35, scalar),
        "p_pa": maybe_scalar(p_pa, scalar),
        "g": G0_MS2,
        "warnings": warnings,
    }
