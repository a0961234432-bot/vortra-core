"""Taguchi S/N orthogonal array robustness & Tornado one-at-a-time sensitivity analysis."""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from vortra_core.analysis.montecarlo import _estimate_epoxy_coating_mass_kg
from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.solver import solve_batch, solve_single
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel

# Exact Taguchi L9 (3^4) orthogonal array
_TAGUCHI_L9: tuple[tuple[int, ...], ...] = (
    (0, 0, 0, 0),
    (0, 1, 1, 1),
    (0, 2, 2, 2),
    (1, 0, 1, 2),
    (1, 1, 2, 0),
    (1, 2, 0, 1),
    (2, 0, 2, 1),
    (2, 1, 0, 2),
    (2, 2, 1, 0),
)

# Exact Taguchi L18 (2^1 x 3^7) orthogonal array
_TAGUCHI_L18: tuple[tuple[int, ...], ...] = (
    (0, 0, 0, 0, 0, 0, 0, 0),
    (0, 0, 1, 1, 1, 1, 1, 1),
    (0, 0, 2, 2, 2, 2, 2, 2),
    (0, 1, 0, 0, 1, 1, 2, 2),
    (0, 1, 1, 1, 2, 2, 0, 0),
    (0, 1, 2, 2, 0, 0, 1, 1),
    (0, 2, 0, 1, 0, 2, 1, 2),
    (0, 2, 1, 2, 1, 0, 2, 0),
    (0, 2, 2, 0, 2, 1, 0, 1),
    (1, 0, 0, 2, 2, 1, 1, 0),
    (1, 0, 1, 0, 0, 2, 2, 1),
    (1, 0, 2, 1, 1, 0, 0, 2),
    (1, 1, 0, 1, 2, 0, 2, 1),
    (1, 1, 1, 2, 0, 1, 0, 2),
    (1, 1, 2, 0, 1, 2, 1, 0),
    (1, 2, 0, 2, 1, 2, 0, 1),
    (1, 2, 1, 0, 2, 0, 1, 2),
    (1, 2, 2, 1, 0, 1, 2, 0),
)

# L8 (2^7) outer noise array for 5 noise factors (cols 0..4)
_NOISE_L8: tuple[tuple[int, ...], ...] = (
    (0, 0, 0, 0, 0),
    (0, 0, 1, 1, 1),
    (0, 1, 0, 1, 1),
    (0, 1, 1, 0, 0),
    (1, 0, 0, 1, 0),
    (1, 0, 1, 0, 1),
    (1, 1, 0, 0, 1),
    (1, 1, 1, 1, 0),
)

_SOLVE_BATCH_PARAMS: frozenset[str] = frozenset(
    {
        "temperature_c",
        "altitude_m",
        "span_m",
        "aspect_ratio",
        "taper_ratio",
        "rib_spacing_m",
        "oew_delta_kg",
        "mtow_des_kg",
        "w_act_kg",
        "v_cruise_ms",
        "f_rough",
        "cd_misc",
        "eta_p_nom",
        "eta_tot_scale",
        "capacity_ah",
        "v0_v",
        "k1_v_per_ah",
        "dcir_ohm",
        "peukert_n",
        "cardboard_scale",
        "cardboard_coating_factor",
        "rigid_t_skin_m",
        "rigid_tau_allow_pa",
        "relative_humidity_pct",
        "spar_od_m",
        "spar_thickness_m",
        "spar_xc_pa",
        "boom_od_m",
        "volume_h",
    }
)


def _check_finite(v: float, name: str) -> float:
    fv = float(v)
    if not math.isfinite(fv):
        raise PhysicsValidationError(f"{name} must be finite, got {v}")
    return fv


class TaguchiFactor(BaseModel):
    """Control factor with 2 or 3 discrete design levels."""

    model_config = ConfigDict(extra="forbid")

    name: str
    levels: list[float]

    @model_validator(mode="after")
    def _validate(self) -> TaguchiFactor:
        if self.name not in _SOLVE_BATCH_PARAMS:
            raise PhysicsValidationError(f"Unsupported Taguchi control factor '{self.name}'")
        if len(self.levels) not in (2, 3):
            raise PhysicsValidationError(
                f"TaguchiFactor '{self.name}' must have 2 or 3 levels, got {len(self.levels)}"
            )
        for idx, lv in enumerate(self.levels):
            _check_finite(lv, f"TaguchiFactor({self.name}).levels[{idx}]")
        return self


class TaguchiRunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_index: int
    factor_levels: dict[str, float]
    mean_kpi: float
    std_kpi: float
    sn_ratio_db: float
    collapse_count: int


class TaguchiResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    array_type: Literal["L9", "L18"]
    target_kpi: str
    sn_type: Literal["larger_is_better", "smaller_is_better", "nominal_is_best"]
    runs: list[TaguchiRunResult]
    factor_effects: dict[str, dict[str, float]] = Field(default_factory=dict)
    ranked_factors: list[str] = Field(default_factory=list)
    best_levels: dict[str, float] = Field(default_factory=dict)


class TornadoParamSpec(BaseModel):
    """Parameter specification for one-at-a-time Tornado sensitivity."""

    model_config = ConfigDict(extra="forbid")

    name: str
    label: str = ""
    low: float | None = None
    high: float | None = None
    rel_delta: float = 0.10

    @model_validator(mode="after")
    def _validate(self) -> TornadoParamSpec:
        if not self.name or not self.name.strip():
            raise PhysicsValidationError("TornadoParamSpec.name must be non-empty")
        if self.low is not None:
            _check_finite(self.low, f"TornadoParamSpec({self.name}).low")
        if self.high is not None:
            _check_finite(self.high, f"TornadoParamSpec({self.name}).high")
        if self.low is not None and self.high is not None and self.low > self.high:
            raise PhysicsValidationError(
                f"TornadoParamSpec({self.name}): low ({self.low}) > high ({self.high})"
            )
        _check_finite(self.rel_delta, f"TornadoParamSpec({self.name}).rel_delta")
        if self.rel_delta <= 0.0:
            raise PhysicsValidationError(
                f"TornadoParamSpec({self.name}).rel_delta must be > 0, got {self.rel_delta}"
            )
        return self


class TornadoBar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parameter: str
    label: str
    param_low: float
    param_base: float
    param_high: float
    low_val: float
    base_val: float
    high_val: float
    swing: float
    sensitivity_slope: float


class TornadoResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_kpi: str
    base_val: float
    bars: list[TornadoBar]


def _default_taguchi_factors(
    spec: AircraftSpec,
    array_type: Literal["L9", "L18"],
) -> list[TaguchiFactor]:
    b = spec.wing.span_m
    ar = spec.wing.aspect_ratio
    vcr = spec.mission.v_cruise_ms
    rib = spec.wing.rib_spacing_m
    lam = spec.wing.taper_ratio

    if array_type == "L9":
        return [
            TaguchiFactor(name="span_m", levels=[0.90 * b, b, 1.10 * b]),
            TaguchiFactor(name="aspect_ratio", levels=[max(3.5, 0.90 * ar), ar, 1.10 * ar]),
            TaguchiFactor(name="v_cruise_ms", levels=[max(12.5, 0.90 * vcr), vcr, 1.10 * vcr]),
            TaguchiFactor(name="rib_spacing_m", levels=[max(0.06, 0.85 * rib), rib, min(0.25, 1.15 * rib)]),
        ]

    # L18: 2-level factor + up to 7 three-level factors
    lam_lo = max(0.40, lam - 0.15)
    lam_hi = min(1.00, lam + 0.15)
    if lam_lo >= lam_hi:
        lam_lo, lam_hi = 0.55, 0.85
    return [
        TaguchiFactor(name="taper_ratio", levels=[lam_lo, lam_hi]),
        TaguchiFactor(name="span_m", levels=[0.90 * b, b, 1.10 * b]),
        TaguchiFactor(name="aspect_ratio", levels=[max(3.5, 0.90 * ar), ar, 1.10 * ar]),
        TaguchiFactor(name="v_cruise_ms", levels=[max(12.5, 0.90 * vcr), vcr, 1.10 * vcr]),
        TaguchiFactor(name="rib_spacing_m", levels=[max(0.06, 0.85 * rib), rib, min(0.25, 1.15 * rib)]),
        TaguchiFactor(name="capacity_ah", levels=[0.90 * spec.battery.capacity_ah, spec.battery.capacity_ah, 1.10 * spec.battery.capacity_ah]),
    ]


def _compute_sn_db(
    y_vals: np.ndarray,
    sn_type: Literal["larger_is_better", "smaller_is_better", "nominal_is_best"],
) -> float:
    finite = y_vals[np.isfinite(y_vals)]
    if finite.size == 0:
        return -120.0
    if sn_type == "larger_is_better":
        if bool(np.any(finite <= 0.0)):
            return -120.0
        return float(-10.0 * np.log10(np.mean(1.0 / (finite**2))))
    if sn_type == "smaller_is_better":
        ms = float(np.mean(finite**2))
        if ms <= 0.0:
            return 120.0
        return float(-10.0 * np.log10(ms))
    if sn_type == "nominal_is_best":
        var = float(np.var(finite, ddof=1)) if finite.size > 1 else 0.0
        if var <= 1e-18:
            return 120.0
        return float(10.0 * np.log10((float(np.mean(finite)) ** 2) / var))
    raise PhysicsValidationError(f"Unsupported sn_type: {sn_type}")


def run_taguchi_sn(
    spec: AircraftSpec,
    *,
    array_type: Literal["L9", "L18"] = "L9",
    target_kpi: str = "t_real_min",
    sn_type: Literal["larger_is_better", "smaller_is_better", "nominal_is_best"] = "larger_is_better",
    factors: list[TaguchiFactor] | None = None,
    mode: FidelityLevel = "L1",
    caliber: Literal["limit", "bom"] = "limit",
) -> TaguchiResult:
    """Evaluate Taguchi L9/L18 orthogonal array over control factors × 5-factor outer noise array."""
    ctrl_factors = _default_taguchi_factors(spec, array_type) if factors is None else list(factors)
    if not ctrl_factors:
        raise PhysicsValidationError("Taguchi analysis requires at least 1 control factor")

    if array_type == "L9":
        if len(ctrl_factors) > 4:
            raise PhysicsValidationError(f"Taguchi L9 supports at most 4 factors, got {len(ctrl_factors)}")
        for f in ctrl_factors:
            if len(f.levels) != 3:
                raise PhysicsValidationError(f"Taguchi L9 requires 3 levels per factor, '{f.name}' has {len(f.levels)}")
        oa = _TAGUCHI_L9
        col_indices = list(range(len(ctrl_factors)))
    elif array_type == "L18":
        if len(ctrl_factors) > 8:
            raise PhysicsValidationError(f"Taguchi L18 supports at most 8 factors, got {len(ctrl_factors)}")
        has_two_lvl = len(ctrl_factors[0].levels) == 2
        if has_two_lvl:
            for f in ctrl_factors[1:]:
                if len(f.levels) != 3:
                    raise PhysicsValidationError(
                        f"Taguchi L18 factors after col 0 must have 3 levels; '{f.name}' has {len(f.levels)}"
                    )
            col_indices = list(range(len(ctrl_factors)))
        else:
            if len(ctrl_factors) > 7:
                raise PhysicsValidationError("Taguchi L18 supports at most 7 three-level factors")
            for f in ctrl_factors:
                if len(f.levels) != 3:
                    raise PhysicsValidationError(
                        f"Taguchi L18 factor '{f.name}' has {len(f.levels)} levels"
                    )
            col_indices = list(range(1, len(ctrl_factors) + 1))
        oa = _TAGUCHI_L18
    else:
        raise PhysicsValidationError(f"Unsupported Taguchi array_type: {array_type}")

    n_ctrl = len(oa)
    n_noise = len(_NOISE_L8)
    m_epoxy = _estimate_epoxy_coating_mass_kg(spec)
    epoxy_delta = 0.25 * m_epoxy

    noise_levels = {
        "temperature_c": (15.0, 35.0),
        "relative_humidity_pct": (50.0, 90.0),
        "cardboard_scale": (0.90, 1.10),
        "oew_delta_kg": (-epoxy_delta, epoxy_delta),
        "eta_tot_scale": (0.92, 1.08),
    }

    total_runs = n_ctrl * n_noise
    overrides: dict[str, np.ndarray] = {
        f.name: np.empty(total_runs, dtype=np.float64) for f in ctrl_factors
    }
    for nk in noise_levels:
        if nk not in overrides:
            overrides[nk] = np.empty(total_runs, dtype=np.float64)

    for i_ctrl, row in enumerate(oa):
        for i_noise, nrow in enumerate(
            _NOISE_L8
        ):
            idx = i_ctrl * n_noise + i_noise
            for nk, (lo_n, hi_n) in noise_levels.items():
                n_col = list(noise_levels.keys()).index(nk)
                overrides[nk][idx] = lo_n if nrow[n_col] == 0 else hi_n
            for f, col_idx in zip(ctrl_factors, col_indices, strict=True):
                overrides[f.name][idx] = f.levels[row[col_idx]]

    batch_res = solve_batch(spec, overrides=overrides, mode=mode, caliber=caliber, raise_on_collapse=False)
    if target_kpi not in batch_res:
        raise PhysicsValidationError(f"Unknown target_kpi '{target_kpi}' for Taguchi analysis")

    y_all = np.asarray(batch_res[target_kpi], dtype=np.float64).reshape(n_ctrl, n_noise)
    coll_all = np.asarray(batch_res["voltage_collapse"], dtype=bool).reshape(n_ctrl, n_noise)

    runs: list[TaguchiRunResult] = []
    for i_ctrl, row in enumerate(oa):
        y_row = y_all[i_ctrl]
        finite = y_row[np.isfinite(y_row)]
        mean_k = float(np.mean(finite)) if finite.size > 0 else float("nan")
        std_k = float(np.std(finite, ddof=0)) if finite.size > 0 else float("nan")
        sn_db = _compute_sn_db(y_row, sn_type)
        levels_map = {
            f.name: float(f.levels[row[col_idx]])
            for f, col_idx in zip(ctrl_factors, col_indices, strict=True)
        }
        runs.append(
            TaguchiRunResult(
                run_index=i_ctrl + 1,
                factor_levels=levels_map,
                mean_kpi=mean_k,
                std_kpi=std_k,
                sn_ratio_db=sn_db,
                collapse_count=int(np.sum(coll_all[i_ctrl])),
            )
        )

    factor_effects: dict[str, dict[str, float]] = {}
    deltas: dict[str, float] = {}
    best_levels: dict[str, float] = {}
    for f, col_idx in zip(ctrl_factors, col_indices, strict=True):
        eff: dict[str, float] = {}
        lvl_sn_pairs: list[tuple[float, float]] = []
        for lvl_idx, lvl_val in enumerate(f.levels):
            sn_vals = [runs[r].sn_ratio_db for r in range(n_ctrl) if oa[r][col_idx] == lvl_idx]
            avg_sn = float(np.mean(sn_vals))
            eff[f"{lvl_val:.6g}"] = avg_sn
            lvl_sn_pairs.append((lvl_val, avg_sn))
        delta_db = max(v for _, v in lvl_sn_pairs) - min(v for _, v in lvl_sn_pairs)
        eff["delta_db"] = float(delta_db)
        factor_effects[f.name] = eff
        deltas[f.name] = float(delta_db)
        best_levels[f.name] = float(max(lvl_sn_pairs, key=lambda pair: pair[1])[0])

    ranked_factors = sorted(deltas.keys(), key=lambda k: deltas[k], reverse=True)
    return TaguchiResult(
        array_type=array_type,
        target_kpi=target_kpi,
        sn_type=sn_type,
        runs=runs,
        factor_effects=factor_effects,
        ranked_factors=ranked_factors,
        best_levels=best_levels,
    )


def _get_base_param_value(spec: AircraftSpec, name: str) -> float:
    direct_map: dict[str, float] = {
        "temperature_c": spec.mission.temperature_c,
        "altitude_m": spec.mission.altitude_m,
        "relative_humidity_pct": spec.mission.relative_humidity_pct,
        "span_m": spec.wing.span_m,
        "aspect_ratio": spec.wing.aspect_ratio,
        "taper_ratio": spec.wing.taper_ratio,
        "rib_spacing_m": spec.wing.rib_spacing_m,
        "v_cruise_ms": spec.mission.v_cruise_ms,
        "f_rough": spec.airfoil.f_rough,
        "cd_misc": spec.fuselage.cd_misc,
        "eta_p_nom": spec.propulsion.eta_p,
        "eta_tot_scale": 1.0,
        "cardboard_scale": 1.0,
        "oew_delta_kg": 0.0,
        "capacity_ah": spec.battery.capacity_ah,
        "dcir_ohm": spec.battery.dcir_ohm,
        "peukert_n": spec.battery.peukert_n,
        "spar_od_m": spec.structure.spar_od_m,
        "spar_thickness_m": spec.structure.spar_thickness_m,
        "spar_xc_pa": spec.structure.spar_xc_pa,
        "boom_od_m": spec.structure.boom_od_m,
        "volume_h": spec.tail.volume_h,
        "cardboard_coating_factor": spec.cardboard.coating_factor,
        "rigid_t_skin_m": spec.rigid_skin.t_skin_m,
        "rigid_tau_allow_pa": spec.rigid_skin.tau_allow_pa,
    }
    if name in direct_map:
        return float(direct_map[name])
    if "." in name:
        cur: Any = spec
        for part in name.split("."):
            if not hasattr(cur, part):
                raise PhysicsValidationError(f"Unknown AircraftSpec attribute path '{name}'")
            cur = getattr(cur, part)
        return float(cur)
    raise PhysicsValidationError(f"Unsupported Tornado parameter '{name}'")


def _default_tornado_params(spec: AircraftSpec) -> list[TornadoParamSpec]:
    m_epoxy = _estimate_epoxy_coating_mass_kg(spec)
    skin_params = (
        [
            TornadoParamSpec(name="rigid_t_skin_m", label="Rigid Skin Thickness (m)", rel_delta=0.10),
            TornadoParamSpec(name="rigid_tau_allow_pa", label="Rigid Skin Shear Allowable (Pa)", rel_delta=0.10),
        ]
        if spec.structure.skin_mode == "composite_or_rigid"
        else [
            TornadoParamSpec(
                name="cardboard_scale",
                label="Cardboard Batch Factor",
                low=0.90,
                high=1.10,
            ),
        ]
    )
    return [
        TornadoParamSpec(name="span_m", label="Wing Span (m)", rel_delta=0.10),
        TornadoParamSpec(name="aspect_ratio", label="Aspect Ratio", rel_delta=0.10),
        TornadoParamSpec(
            name="taper_ratio",
            label="Taper Ratio",
            low=max(0.20, spec.wing.taper_ratio * 0.90),
            high=min(1.00, spec.wing.taper_ratio * 1.10),
        ),
        TornadoParamSpec(name="v_cruise_ms", label="Cruise Speed (m/s)", rel_delta=0.10),
        TornadoParamSpec(name="rib_spacing_m", label="Rib Spacing (m)", rel_delta=0.10),
        TornadoParamSpec(
            name="temperature_c",
            label="Ambient Temperature (C)",
            low=15.0,
            high=35.0,
        ),
        TornadoParamSpec(
            name="relative_humidity_pct",
            label="Relative Humidity (%)",
            low=50.0,
            high=90.0,
        ),
        *skin_params,
        TornadoParamSpec(
            name="eta_tot_scale",
            label="Propulsion Efficiency Factor",
            low=0.92,
            high=1.08,
        ),
        TornadoParamSpec(
            name="oew_delta_kg",
            label="Epoxy/Coating Mass Delta (kg)",
            low=-0.25 * m_epoxy,
            high=0.25 * m_epoxy,
        ),
        TornadoParamSpec(name="capacity_ah", label="Battery Capacity (Ah)", rel_delta=0.10),
        TornadoParamSpec(name="dcir_ohm", label="Battery DCIR (Ohm)", rel_delta=0.10),
        TornadoParamSpec(
            name="f_rough",
            label="Surface Roughness Factor",
            low=max(0.50, spec.airfoil.f_rough * 0.90),
            high=min(1.00, spec.airfoil.f_rough * 1.10),
        ),
        TornadoParamSpec(name="spar_xc_pa", label="Spar Compressive Allow (Pa)", rel_delta=0.10),
    ]


def _extract_bundle_kpi(bundle_dict: dict[str, Any], kpi: str) -> float:
    for section in ("mass", "aerodynamics", "stability", "propulsion", "structures", "loads"):
        sub = bundle_dict.get(section, {})
        if isinstance(sub, dict) and kpi in sub:
            return float(sub[kpi])
    raise PhysicsValidationError(f"Unknown KPI '{kpi}' in SolveBundle")


def run_tornado_sensitivity(
    spec: AircraftSpec,
    *,
    target_kpi: str = "t_real_min",
    parameters: list[TornadoParamSpec] | None = None,
    rel_delta: float = 0.10,
    mode: FidelityLevel = "L1",
    caliber: Literal["limit", "bom"] = "limit",
) -> TornadoResult:
    """One-at-a-time bounded / ±10% sensitivity ranked by KPI swing."""
    _check_finite(rel_delta, "rel_delta")
    if rel_delta <= 0.0:
        raise PhysicsValidationError(f"rel_delta must be > 0, got {rel_delta}")

    params = _default_tornado_params(spec) if parameters is None else list(parameters)
    if not params:
        raise PhysicsValidationError("Tornado sensitivity requires at least 1 parameter")

    # Separate batch-supported parameters from dotted AircraftSpec overrides
    batch_specs: list[tuple[TornadoParamSpec, float, float, float]] = []
    spec_specs: list[tuple[TornadoParamSpec, float, float, float]] = []

    for p in params:
        base_p = _get_base_param_value(spec, p.name)
        delta_use = p.rel_delta if parameters is not None else (rel_delta if p.low is None and p.high is None else p.rel_delta)
        lo_p = p.low if p.low is not None else (base_p * (1.0 - delta_use) if base_p != 0.0 else -delta_use)
        hi_p = p.high if p.high is not None else (base_p * (1.0 + delta_use) if base_p != 0.0 else delta_use)
        if p.name == "taper_ratio" or p.name == "f_rough":
            hi_p = min(1.0, hi_p)
        if p.name in _SOLVE_BATCH_PARAMS:
            batch_specs.append((p, lo_p, base_p, hi_p))
        else:
            spec_specs.append((p, lo_p, base_p, hi_p))

    # Baseline scalar evaluation via solve_batch (matches solve_single < 1e-12)
    base_res = solve_batch(
        spec,
        overrides={"temperature_c": np.array([spec.mission.temperature_c], dtype=np.float64)},
        mode=mode,
        caliber=caliber,
        raise_on_collapse=False,
    )
    if target_kpi not in base_res:
        raise PhysicsValidationError(f"Unknown target_kpi '{target_kpi}' for Tornado analysis")
    base_val = float(base_res[target_kpi][0])

    bars: list[TornadoBar] = []

    if batch_specs:
        n_eval = 2 * len(batch_specs)
        # Build single vectorized batch where row 2*k is low, row 2*k+1 is high
        ovr: dict[str, np.ndarray] = {}
        for p, _lo, base_p, _hi in batch_specs:
            ovr[p.name] = np.full(n_eval, base_p, dtype=np.float64)
        for k, (p, lo_p, _base_p, hi_p) in enumerate(batch_specs):
            ovr[p.name][2 * k] = lo_p
            ovr[p.name][2 * k + 1] = hi_p

        b_out = solve_batch(spec, overrides=ovr, mode=mode, caliber=caliber, raise_on_collapse=False)
        y_vec = np.asarray(b_out[target_kpi], dtype=np.float64)
        for k, (p, lo_p, base_p, hi_p) in enumerate(batch_specs):
            low_v = float(y_vec[2 * k])
            high_v = float(y_vec[2 * k + 1])
            vals = [v for v in (low_v, base_val, high_v) if math.isfinite(v)]
            swing = float(max(vals) - min(vals)) if len(vals) >= 2 else 0.0
            span_p = hi_p - lo_p
            slope = (
                (high_v - low_v) / span_p
                if (abs(span_p) > 1e-15 and math.isfinite(low_v) and math.isfinite(high_v))
                else 0.0
            )
            bars.append(
                TornadoBar(
                    parameter=p.name,
                    label=p.label or p.name,
                    param_low=float(lo_p),
                    param_base=float(base_p),
                    param_high=float(hi_p),
                    low_val=low_v,
                    base_val=base_val,
                    high_val=high_v,
                    swing=swing,
                    sensitivity_slope=float(slope),
                )
            )

    for p, lo_p, base_p, hi_p in spec_specs:
        vals_lh = []
        for val_override in (lo_p, hi_p):
            data = spec.model_dump(mode="python")
            parts = p.name.split(".")
            cur = data
            for part in parts[:-1]:
                cur = cur[part]
            cur[parts[-1]] = val_override
            mod_spec = AircraftSpec.model_validate(data)
            bun = solve_single(mod_spec, mode=mode, caliber=caliber)
            vals_lh.append(_extract_bundle_kpi(bun.model_dump(mode="python"), target_kpi))
        low_v, high_v = vals_lh[0], vals_lh[1]
        vals = [v for v in (low_v, base_val, high_v) if math.isfinite(v)]
        swing = float(max(vals) - min(vals)) if len(vals) >= 2 else 0.0
        span_p = hi_p - lo_p
        slope = (high_v - low_v) / span_p if abs(span_p) > 1e-15 else 0.0
        bars.append(
            TornadoBar(
                parameter=p.name,
                label=p.label or p.name,
                param_low=float(lo_p),
                param_base=float(base_p),
                param_high=float(hi_p),
                low_val=float(low_v),
                base_val=base_val,
                high_val=float(high_v),
                swing=swing,
                sensitivity_slope=float(slope),
            )
        )

    bars.sort(key=lambda b: b.swing, reverse=True)
    return TornadoResult(target_kpi=target_kpi, base_val=base_val, bars=bars)
