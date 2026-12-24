"""L2/L3 CSV ingestors (flow5/XFLR5 polars, thrust-stand, wind-tunnel, aero derivatives)."""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.interpolate import PchipInterpolator

from vortra_core.exceptions import ExtrapolationWarning, PhysicsValidationError
from vortra_core.physics.atmosphere import (
    L0_RHO_25C,
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)


def _normalize_col_name(raw: str) -> str:
    cleaned = raw.strip().lower()
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    return cleaned


def _split_row(line: str, delimiter: str | None) -> list[str]:
    if delimiter is None:
        return [tok.strip() for tok in line.strip().split()]
    return [tok.strip() for tok in next(csv.reader([line], delimiter=delimiter))]


def _parse_tabular_csv(
    csv_path: str | Path,
    required_aliases: dict[str, tuple[str, ...]],
    optional_aliases: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, np.ndarray]:
    path = Path(csv_path)
    if not path.exists():
        raise PhysicsValidationError(f"CSV file not found: '{path}'")
    raw_text = path.read_text(encoding="utf-8-sig")
    if not raw_text.strip():
        raise PhysicsValidationError(f"CSV file is empty: '{path}'")

    lines = [ln for ln in raw_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise PhysicsValidationError(f"CSV file contains no data lines: '{path}'")

    all_aliases: dict[str, tuple[str, ...]] = {**required_aliases, **(optional_aliases or {})}

    header_idx: int | None = None
    delimiter: str | None = ","
    col_map: dict[str, int] = {}

    for idx, line in enumerate(lines):
        # Try comma, semicolon, tab, then whitespace
        for cand_delim in (",", ";", "\t", None):
            tokens = _split_row(line, cand_delim)
            if len(tokens) < len(required_aliases):
                continue
            norm_tokens = [_normalize_col_name(t) for t in tokens]
            matched: dict[str, int] = {}
            for canonical, aliases in all_aliases.items():
                for alias in aliases:
                    if alias in norm_tokens:
                        matched[canonical] = norm_tokens.index(alias)
                        break
            if all(req in matched for req in required_aliases):
                header_idx = idx
                delimiter = cand_delim
                col_map = matched
                break
        if header_idx is not None:
            break

    if header_idx is None:
        raise PhysicsValidationError(
            f"Malformed CSV '{path}': missing required columns {list(required_aliases.keys())}"
        )

    cols: dict[str, list[float]] = {k: [] for k in col_map}
    max_needed_idx = max(col_map.values())

    for row_num, line in enumerate(lines[header_idx + 1 :], start=header_idx + 2):
        tokens = _split_row(line, delimiter)
        if not tokens:
            continue
        # Skip repeated separator/dashed lines often seen in XFLR5/flow5 dumps
        if all(set(t) <= {"-", "=", " "} for t in tokens):
            continue
        if len(tokens) <= max_needed_idx:
            raise PhysicsValidationError(
                f"Malformed CSV '{path}' at line {row_num}: expected >= {max_needed_idx + 1} columns, got {len(tokens)}"
            )
        for canonical, col_idx in col_map.items():
            raw_val = tokens[col_idx]
            try:
                val = float(raw_val)
            except ValueError as exc:
                raise PhysicsValidationError(
                    f"Non-numeric value '{raw_val}' for '{canonical}' at line {row_num} in '{path}'"
                ) from exc
            if not math.isfinite(val):
                raise PhysicsValidationError(
                    f"Non-finite value '{raw_val}' for '{canonical}' at line {row_num} in '{path}'"
                )
            cols[canonical].append(val)

    if len(next(iter(cols.values()))) < 2:
        raise PhysicsValidationError(
            f"CSV '{path}' must contain at least 2 valid data rows for PCHIP interpolation"
        )

    return {k: np.asarray(v, dtype=np.float64) for k, v in cols.items()}


def _ensure_strictly_increasing_x(
    x: np.ndarray,
    *ys: np.ndarray,
    name: str,
    path: Path,
) -> tuple[np.ndarray, list[np.ndarray]]:
    order = np.argsort(x, kind="mergesort")
    x_sorted = x[order]
    ys_sorted = [y[order] for y in ys]

    # Deduplicate identical x if y agrees, else reject ambiguous duplicates
    unique_x: list[float] = []
    unique_ys: list[list[float]] = [[] for _ in ys_sorted]
    for i in range(len(x_sorted)):
        if unique_x and abs(x_sorted[i] - unique_x[-1]) <= 1e-12:
            for j, y_arr in enumerate(ys_sorted):
                if abs(y_arr[i] - unique_ys[j][-1]) > 1e-9:
                    raise PhysicsValidationError(
                        f"Duplicate {name}={x_sorted[i]} with conflicting values in '{path}'"
                    )
            continue
        unique_x.append(float(x_sorted[i]))
        for j, y_arr in enumerate(ys_sorted):
            unique_ys[j].append(float(y_arr[i]))

    if len(unique_x) < 2:
        raise PhysicsValidationError(
            f"CSV '{path}' requires at least 2 distinct {name} points"
        )
    return (
        np.asarray(unique_x, dtype=np.float64),
        [np.asarray(u, dtype=np.float64) for u in unique_ys],
    )


def _bounds_warning(
    *,
    values: np.ndarray,
    bounds: tuple[float, float],
    subsystem: str,
    parameter: str,
    bibkey: str,
) -> list[ExtrapolationWarning]:
    lo, hi = bounds
    mask = (values < lo) | (values > hi)
    if not bool(np.any(mask)):
        return []
    bad = values[mask]
    dist_lo = np.maximum(0.0, lo - bad)
    dist_hi = np.maximum(0.0, bad - hi)
    rep = float(bad[int(np.argmax(np.maximum(dist_lo, dist_hi)))])
    return [
        ExtrapolationWarning(
            code="EXTRAPOLATION_WARN",
            message=f"{parameter}={rep:.6g} outside dataset bounds [{lo}, {hi}]",
            subsystem=subsystem,
            parameter=parameter,
            value=rep,
            bounds=bounds,
            bibkey=bibkey,
        )
    ]


@dataclass
class PolarDataset:
    """2D/3D aerodynamic polar dataset backed by PchipInterpolator."""

    alpha_deg: np.ndarray
    cl: np.ndarray
    cd: np.ndarray
    cm: np.ndarray
    alpha_bounds: tuple[float, float]
    cl_bounds: tuple[float, float]
    source_path: str
    source_kind: str = "flow5"

    def __post_init__(self) -> None:
        self._pchip_cl = PchipInterpolator(self.alpha_deg, self.cl, extrapolate=True)
        self._pchip_cd = PchipInterpolator(self.alpha_deg, self.cd, extrapolate=True)
        self._pchip_cm = PchipInterpolator(self.alpha_deg, self.cm, extrapolate=True)

        # Build primary monotonic lift-slope branch up to stall peak for CL -> alpha inversion
        i_max = int(np.argmax(self.cl))
        if i_max >= 1 and bool(np.all(np.diff(self.cl[: i_max + 1]) > 0.0)):
            cl_branch = self.cl[: i_max + 1]
            a_branch = self.alpha_deg[: i_max + 1]
        else:
            # Fallback: longest strictly increasing segment or sorted unique CL pairs
            order = np.argsort(self.cl)
            cl_sorted = self.cl[order]
            a_sorted = self.alpha_deg[order]
            keep = np.concatenate(([True], np.diff(cl_sorted) > 1e-12))
            cl_branch = cl_sorted[keep]
            a_branch = a_sorted[keep]
        if len(cl_branch) < 2:
            raise PhysicsValidationError(f"Polar '{self.source_path}' has non-invertible CL curve")
        self._cl_branch_bounds = (float(cl_branch[0]), float(cl_branch[-1]))
        self._pchip_alpha_from_cl = PchipInterpolator(cl_branch, a_branch, extrapolate=True)

    @property
    def cl_max(self) -> float:
        return float(np.max(self.cl))

    @property
    def cd_min(self) -> float:
        return float(np.min(self.cd))

    def lookup_by_alpha(self, alpha_deg: float | np.ndarray) -> dict[str, Any]:
        scalar = is_scalar_value(alpha_deg)
        a = as_float64(alpha_deg, "alpha_deg")
        cl = np.asarray(self._pchip_cl(a), dtype=np.float64)
        cd = np.asarray(self._pchip_cd(a), dtype=np.float64)
        cm = np.asarray(self._pchip_cm(a), dtype=np.float64)
        warnings = _bounds_warning(
            values=a,
            bounds=self.alpha_bounds,
            subsystem="aerodynamics",
            parameter="alpha_deg",
            bibkey=f"L2_{self.source_kind}",
        )
        return {
            "alpha_deg": maybe_scalar(a, scalar),
            "cl": maybe_scalar(cl, scalar),
            "cd": maybe_scalar(cd, scalar),
            "cm": maybe_scalar(cm, scalar),
            "warnings": warnings,
        }

    def lookup_by_cl(self, cl_target: float | np.ndarray) -> dict[str, Any]:
        scalar = is_scalar_value(cl_target)
        cl_req = as_float64(cl_target, "cl")
        alpha = np.asarray(self._pchip_alpha_from_cl(cl_req), dtype=np.float64)
        cd = np.asarray(self._pchip_cd(alpha), dtype=np.float64)
        cm = np.asarray(self._pchip_cm(alpha), dtype=np.float64)
        warnings = _bounds_warning(
            values=cl_req,
            bounds=self._cl_branch_bounds,
            subsystem="aerodynamics",
            parameter="cl",
            bibkey=f"L2_{self.source_kind}",
        )
        return {
            "alpha_deg": maybe_scalar(alpha, scalar),
            "cl": maybe_scalar(cl_req, scalar),
            "cd": maybe_scalar(cd, scalar),
            "cm": maybe_scalar(cm, scalar),
            "warnings": warnings,
        }


@dataclass
class ThrustStandDataset:
    """Experimental thrust-stand J-curve dataset implementing PropulsionPlugin."""

    j: np.ndarray
    ct: np.ndarray
    cp: np.ndarray
    eta_p: np.ndarray
    j_bounds: tuple[float, float]
    diameter_m: float
    rpm_nominal: float
    source_path: str

    def __post_init__(self) -> None:
        self._pchip_ct = PchipInterpolator(self.j, self.ct, extrapolate=True)
        self._pchip_cp = PchipInterpolator(self.j, self.cp, extrapolate=True)
        self._pchip_eta = PchipInterpolator(self.j, self.eta_p, extrapolate=True)
        self.eta_p_nom: float = float(np.max(self.eta_p)) if float(np.max(self.eta_p)) > 0.0 else 1.0

    def lookup(self, j: float | np.ndarray) -> dict[str, Any]:
        scalar = is_scalar_value(j)
        j_arr = require_nonneg(j, "advance_ratio_j")
        ct = np.asarray(self._pchip_ct(j_arr), dtype=np.float64)
        cp = np.asarray(self._pchip_cp(j_arr), dtype=np.float64)
        eta_p = np.asarray(self._pchip_eta(j_arr), dtype=np.float64)
        warnings = _bounds_warning(
            values=j_arr,
            bounds=self.j_bounds,
            subsystem="propulsion",
            parameter="advance_ratio",
            bibkey="L2_L3_ThrustStand",
        )
        return {
            "advance_ratio_j": maybe_scalar(j_arr, scalar),
            "ct": maybe_scalar(ct, scalar),
            "cp": maybe_scalar(cp, scalar),
            "eta_p": maybe_scalar(eta_p, scalar),
            "warnings": warnings,
        }

    def eval_thrust_power(
        self,
        airspeed_ms: float | np.ndarray,
        rpm: float | np.ndarray | None = None,
        rho_kg_m3: float | np.ndarray = L0_RHO_25C,
    ) -> dict[str, Any]:
        rpm_use = self.rpm_nominal if rpm is None else rpm
        scalar = (
            is_scalar_value(airspeed_ms)
            and is_scalar_value(rpm_use)
            and is_scalar_value(rho_kg_m3)
        )
        v = require_nonneg(airspeed_ms, "airspeed_ms")
        rpm_arr = require_positive(rpm_use, "rpm")
        rho = require_positive(rho_kg_m3, "rho_kg_m3")

        n_rps = rpm_arr / 60.0
        d = self.diameter_m
        j = v / (n_rps * d)
        res = self.lookup(j)
        ct = as_float64(res["ct"], "ct")
        cp = as_float64(res["cp"], "cp")
        eta_p = as_float64(res["eta_p"], "eta_p")
        thrust_n = ct * rho * (n_rps**2) * (d**4)
        power_shaft_w = cp * rho * (n_rps**3) * (d**5)
        return {
            "advance_ratio_j": maybe_scalar(j, scalar),
            "ct": maybe_scalar(ct, scalar),
            "cp": maybe_scalar(cp, scalar),
            "eta_p": maybe_scalar(eta_p, scalar),
            "thrust_n": maybe_scalar(thrust_n, scalar),
            "power_shaft_w": maybe_scalar(power_shaft_w, scalar),
            "warnings": res["warnings"],
        }


@dataclass
class AeroDerivativesDataset:
    """L2/L3 VLM/DATCOM/wind-tunnel aerodynamic and stability derivatives dataset."""

    alpha_deg: np.ndarray
    cl: np.ndarray
    cd: np.ndarray
    cm: np.ndarray
    cmq: np.ndarray
    cnb: np.ndarray
    alpha_bounds: tuple[float, float]
    cl_bounds: tuple[float, float]
    source_path: str

    def __post_init__(self) -> None:
        self._pchip_cl = PchipInterpolator(self.alpha_deg, self.cl, extrapolate=True)
        self._pchip_cd = PchipInterpolator(self.alpha_deg, self.cd, extrapolate=True)
        self._pchip_cm = PchipInterpolator(self.alpha_deg, self.cm, extrapolate=True)
        self._pchip_cmq = PchipInterpolator(self.alpha_deg, self.cmq, extrapolate=True)
        self._pchip_cnb = PchipInterpolator(self.alpha_deg, self.cnb, extrapolate=True)

        i_max = int(np.argmax(self.cl))
        if i_max >= 1 and bool(np.all(np.diff(self.cl[: i_max + 1]) > 0.0)):
            cl_branch = self.cl[: i_max + 1]
            a_branch = self.alpha_deg[: i_max + 1]
        else:
            order = np.argsort(self.cl)
            cl_sorted = self.cl[order]
            a_sorted = self.alpha_deg[order]
            keep = np.concatenate(([True], np.diff(cl_sorted) > 1e-12))
            cl_branch = cl_sorted[keep]
            a_branch = a_sorted[keep]
        if len(cl_branch) < 2:
            raise PhysicsValidationError(
                f"Aero derivatives CSV '{self.source_path}' has non-invertible CL curve"
            )
        self._cl_branch_bounds = (float(cl_branch[0]), float(cl_branch[-1]))
        self._pchip_alpha_from_cl = PchipInterpolator(cl_branch, a_branch, extrapolate=True)

    def lookup_by_alpha(self, alpha_deg: float | np.ndarray) -> dict[str, Any]:
        scalar = is_scalar_value(alpha_deg)
        a = as_float64(alpha_deg, "alpha_deg")
        warnings = _bounds_warning(
            values=a,
            bounds=self.alpha_bounds,
            subsystem="stability",
            parameter="alpha_deg",
            bibkey="L2_AeroDerivatives",
        )
        return {
            "alpha_deg": maybe_scalar(a, scalar),
            "cl": maybe_scalar(np.asarray(self._pchip_cl(a), dtype=np.float64), scalar),
            "cd": maybe_scalar(np.asarray(self._pchip_cd(a), dtype=np.float64), scalar),
            "cm": maybe_scalar(np.asarray(self._pchip_cm(a), dtype=np.float64), scalar),
            "cmq": maybe_scalar(np.asarray(self._pchip_cmq(a), dtype=np.float64), scalar),
            "cnb": maybe_scalar(np.asarray(self._pchip_cnb(a), dtype=np.float64), scalar),
            "warnings": warnings,
        }

    def lookup_by_cl(self, cl_target: float | np.ndarray) -> dict[str, Any]:
        scalar = is_scalar_value(cl_target)
        cl_req = as_float64(cl_target, "cl")
        a = np.asarray(self._pchip_alpha_from_cl(cl_req), dtype=np.float64)
        warnings = _bounds_warning(
            values=cl_req,
            bounds=self._cl_branch_bounds,
            subsystem="stability",
            parameter="cl",
            bibkey="L2_AeroDerivatives",
        )
        return {
            "alpha_deg": maybe_scalar(a, scalar),
            "cl": maybe_scalar(cl_req, scalar),
            "cd": maybe_scalar(np.asarray(self._pchip_cd(a), dtype=np.float64), scalar),
            "cm": maybe_scalar(np.asarray(self._pchip_cm(a), dtype=np.float64), scalar),
            "cmq": maybe_scalar(np.asarray(self._pchip_cmq(a), dtype=np.float64), scalar),
            "cnb": maybe_scalar(np.asarray(self._pchip_cnb(a), dtype=np.float64), scalar),
            "warnings": warnings,
        }


_POLAR_ALIASES = {
    "alpha_deg": ("alpha_deg", "alpha", "aoa", "aoa_deg"),
    "cl": ("cl", "c_l"),
    "cd": ("cd", "c_d", "cdtot", "cd_tot"),
    "cm": ("cm", "c_m", "cm_25", "cm25"),
}


def ingest_flow5_polar(csv_path: str | Path) -> PolarDataset:
    """Ingest a flow5 or XFLR5 2D/3D polar CSV into a PCHIP PolarDataset."""
    path = Path(csv_path)
    cols = _parse_tabular_csv(path, required_aliases=_POLAR_ALIASES)
    if bool(np.any(cols["cd"] <= 0.0)):
        raise PhysicsValidationError(f"CD values must be > 0 in polar '{path}'")
    alpha_u, [cl_u, cd_u, cm_u] = _ensure_strictly_increasing_x(
        cols["alpha_deg"], cols["cl"], cols["cd"], cols["cm"], name="alpha_deg", path=path
    )
    return PolarDataset(
        alpha_deg=alpha_u,
        cl=cl_u,
        cd=cd_u,
        cm=cm_u,
        alpha_bounds=(float(alpha_u[0]), float(alpha_u[-1])),
        cl_bounds=(float(np.min(cl_u)), float(np.max(cl_u))),
        source_path=str(path),
        source_kind="flow5",
    )


def ingest_wind_tunnel_csv(csv_path: str | Path) -> PolarDataset:
    """Ingest an experimental wind-tunnel polar CSV (alpha_deg, CL, CD, Cm)."""
    path = Path(csv_path)
    cols = _parse_tabular_csv(path, required_aliases=_POLAR_ALIASES)
    if bool(np.any(cols["cd"] <= 0.0)):
        raise PhysicsValidationError(f"CD values must be > 0 in wind-tunnel CSV '{path}'")
    alpha_u, [cl_u, cd_u, cm_u] = _ensure_strictly_increasing_x(
        cols["alpha_deg"], cols["cl"], cols["cd"], cols["cm"], name="alpha_deg", path=path
    )
    return PolarDataset(
        alpha_deg=alpha_u,
        cl=cl_u,
        cd=cd_u,
        cm=cm_u,
        alpha_bounds=(float(alpha_u[0]), float(alpha_u[-1])),
        cl_bounds=(float(np.min(cl_u)), float(np.max(cl_u))),
        source_path=str(path),
        source_kind="wind_tunnel",
    )


def ingest_thrust_stand(
    csv_path: str | Path,
    *,
    diameter_m: float = 0.4064,
    rho_kg_m3: float = L0_RHO_25C,
    eta_em: float = 0.84,
) -> ThrustStandDataset:
    """Ingest a 6-10+ pt thrust-stand CSV -> dimensionless (J, CT, CP, eta_p) PCHIP dataset."""
    path = Path(csv_path)
    d = float(require_positive(diameter_m, "diameter_m"))
    rho = float(require_positive(rho_kg_m3, "rho_kg_m3"))
    eem = float(require_positive(eta_em, "eta_em"))

    raw_aliases = {
        "rpm": ("rpm", "prop_rpm"),
        "airspeed_ms": ("airspeed_ms", "airspeed", "v_ms", "v"),
        "thrust_n": ("thrust_n", "thrust", "t_n"),
        "current_a": ("current_a", "current", "i_a"),
        "voltage_v": ("voltage_v", "voltage", "v_batt", "u_v"),
    }
    raw_opt = {
        "torque_nm": ("torque_nm", "torque", "q_nm"),
        "diameter_m": ("diameter_m", "d_m"),
        "rho_kg_m3": ("rho_kg_m3", "rho"),
    }
    dim_aliases = {
        "j": ("j", "advance_ratio", "advance_ratio_j"),
        "ct": ("ct", "c_t"),
        "cp": ("cp", "c_p"),
        "eta_p": ("eta_p", "eta", "prop_eff"),
    }

    try:
        cols = _parse_tabular_csv(path, required_aliases=raw_aliases, optional_aliases=raw_opt)
        rpm = cols["rpm"]
        v = cols["airspeed_ms"]
        thrust = cols["thrust_n"]
        curr = cols["current_a"]
        volt = cols["voltage_v"]

        if bool(np.any(rpm <= 0.0)):
            raise PhysicsValidationError(f"Thrust stand CSV '{path}' has non-positive rpm")
        if bool(np.any(v < 0.0)):
            raise PhysicsValidationError(f"Thrust stand CSV '{path}' has negative airspeed_ms")
        if bool(np.any(curr < 0.0)) or bool(np.any(volt <= 0.0)):
            raise PhysicsValidationError(f"Thrust stand CSV '{path}' has invalid electrical values")

        d_arr = cols.get("diameter_m", np.full_like(rpm, d))
        rho_arr = cols.get("rho_kg_m3", np.full_like(rpm, rho))
        if bool(np.any(d_arr <= 0.0)) or bool(np.any(rho_arr <= 0.0)):
            raise PhysicsValidationError(f"Non-positive diameter or rho in '{path}'")

        n_rps = rpm / 60.0
        j_raw = v / (n_rps * d_arr)
        ct_raw = thrust / (rho_arr * (n_rps**2) * (d_arr**4))
        if "torque_nm" in cols:
            p_shaft = 2.0 * math.pi * n_rps * cols["torque_nm"]
        else:
            p_shaft = curr * volt * eem
        if bool(np.any(p_shaft <= 0.0)):
            raise PhysicsValidationError(f"Non-positive shaft power in '{path}'")
        cp_raw = p_shaft / (rho_arr * (n_rps**3) * (d_arr**5))
        eta_raw = np.where(v > 0.0, (thrust * v) / p_shaft, 0.0)
        rpm_nom = float(np.median(rpm))
        d_nom = float(np.median(d_arr))
    except PhysicsValidationError as raw_exc:
        # Fallback: support direct dimensionless (J, CT, CP, eta_p) CSV
        try:
            cols = _parse_tabular_csv(path, required_aliases=dim_aliases)
        except PhysicsValidationError:
            raise raw_exc from None
        j_raw = cols["j"]
        ct_raw = cols["ct"]
        cp_raw = cols["cp"]
        eta_raw = cols["eta_p"]
        if bool(np.any(j_raw < 0.0)) or bool(np.any(cp_raw <= 0.0)):
            raise PhysicsValidationError(f"Invalid dimensionless J/CP values in '{path}'") from None
        rpm_nom = 6500.0
        d_nom = d

    j_u, [ct_u, cp_u, eta_u] = _ensure_strictly_increasing_x(
        j_raw, ct_raw, cp_raw, eta_raw, name="J", path=path
    )
    return ThrustStandDataset(
        j=j_u,
        ct=ct_u,
        cp=cp_u,
        eta_p=eta_u,
        j_bounds=(float(j_u[0]), float(j_u[-1])),
        diameter_m=d_nom,
        rpm_nominal=rpm_nom,
        source_path=str(path),
    )


def ingest_aero_derivatives(csv_path: str | Path) -> AeroDerivativesDataset:
    """Ingest L2 VLM/DATCOM/wind-tunnel derivatives CSV (alpha_deg, CL, CD, Cm, Cmq, Cnb)."""
    path = Path(csv_path)
    aliases = {
        **_POLAR_ALIASES,
        "cmq": ("cmq", "c_mq"),
        "cnb": ("cnb", "c_nb", "cn_beta", "c_n_beta"),
    }
    cols = _parse_tabular_csv(path, required_aliases=aliases)
    if bool(np.any(cols["cd"] <= 0.0)):
        raise PhysicsValidationError(f"CD values must be > 0 in derivatives CSV '{path}'")
    alpha_u, [cl_u, cd_u, cm_u, cmq_u, cnb_u] = _ensure_strictly_increasing_x(
        cols["alpha_deg"],
        cols["cl"],
        cols["cd"],
        cols["cm"],
        cols["cmq"],
        cols["cnb"],
        name="alpha_deg",
        path=path,
    )
    return AeroDerivativesDataset(
        alpha_deg=alpha_u,
        cl=cl_u,
        cd=cd_u,
        cm=cm_u,
        cmq=cmq_u,
        cnb=cnb_u,
        alpha_bounds=(float(alpha_u[0]), float(alpha_u[-1])),
        cl_bounds=(float(np.min(cl_u)), float(np.max(cl_u))),
        source_path=str(path),
    )
