"""Reproducible vectorized Monte Carlo uncertainty quantification (< 3s, < 1e-12 parity)."""

from __future__ import annotations

import math
import time
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.geometry import compute_geometry, compute_mass_cg
from vortra_core.physics.solver import solve_batch
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel

DistType = Literal["uniform", "normal", "triangular", "rel_uniform", "rel_normal"]

SUPPORTED_MC_PARAMETERS: frozenset[str] = frozenset(
    {
        "temperature_c",
        "altitude_m",
        "span_m",
        "aspect_ratio",
        "taper_ratio",
        "rib_spacing_m",
        "volume_h",
        "spar_od_m",
        "spar_thickness_m",
        "boom_od_m",
        "oew_delta_kg",
        "mtow_des_kg",
        "w_act_kg",
        "v_cruise_ms",
        "f_rough",
        "cd_misc",
        "sweep_qc_deg",
        "cl_max_2d",
        "cm0",
        "dcl_flap",
        "eta_p_nom",
        "eta_tot_scale",
        "static_thrust_n",
        "capacity_ah",
        "v0_v",
        "k1_v_per_ah",
        "dcir_ohm",
        "peukert_n",
        "cardboard_scale",
        "cardboard_d11_nm",
        "cardboard_coating_factor",
        "rigid_t_skin_m",
        "rigid_tau_allow_pa",
        "relative_humidity_pct",
        "d_pin_m",
        "spar_xc_pa",
    }
)


def _require_finite(val: float, name: str) -> float:
    fval = float(val)
    if not math.isfinite(fval):
        raise PhysicsValidationError(f"{name} must be finite, got {val}")
    return fval


class DistributionSpec(BaseModel):
    """Parametric noise distribution specification for Monte Carlo sampling."""

    model_config = ConfigDict(extra="forbid")

    parameter: str
    dist_type: DistType = "uniform"
    low: float | None = None
    high: float | None = None
    mean: float | None = None
    std: float | None = None
    mode: float | None = None
    rel_half_width: float | None = None
    rel_std: float | None = None
    clip_min: float | None = None
    clip_max: float | None = None

    @model_validator(mode="after")
    def _validate(self) -> DistributionSpec:
        if not self.parameter or not self.parameter.strip():
            raise PhysicsValidationError("DistributionSpec.parameter must be non-empty")
        if self.parameter not in SUPPORTED_MC_PARAMETERS:
            raise PhysicsValidationError(
                f"Unsupported Monte Carlo parameter '{self.parameter}'"
            )

        for fname in ("low", "high", "mean", "std", "mode", "rel_half_width", "rel_std", "clip_min", "clip_max"):
            v = getattr(self, fname)
            if v is not None:
                _require_finite(v, f"DistributionSpec({self.parameter}).{fname}")

        if self.dist_type == "uniform":
            if self.low is None or self.high is None:
                raise PhysicsValidationError(f"{self.parameter}: uniform requires low and high")
            if self.low > self.high:
                raise PhysicsValidationError(
                    f"{self.parameter}: uniform low ({self.low}) > high ({self.high})"
                )
        elif self.dist_type == "normal":
            if self.mean is None or self.std is None:
                raise PhysicsValidationError(f"{self.parameter}: normal requires mean and std")
            if self.std < 0.0:
                raise PhysicsValidationError(f"{self.parameter}: normal std ({self.std}) < 0")
        elif self.dist_type == "triangular":
            if self.low is None or self.mode is None or self.high is None:
                raise PhysicsValidationError(
                    f"{self.parameter}: triangular requires low, mode, and high"
                )
            if not (self.low <= self.mode <= self.high) or self.low >= self.high:
                raise PhysicsValidationError(
                    f"{self.parameter}: triangular requires low <= mode <= high and low < high"
                )
        elif self.dist_type == "rel_uniform":
            if self.rel_half_width is None:
                raise PhysicsValidationError(
                    f"{self.parameter}: rel_uniform requires rel_half_width"
                )
            if self.rel_half_width < 0.0:
                raise PhysicsValidationError(
                    f"{self.parameter}: rel_half_width ({self.rel_half_width}) < 0"
                )
        elif self.dist_type == "rel_normal":
            if self.rel_std is None:
                raise PhysicsValidationError(f"{self.parameter}: rel_normal requires rel_std")
            if self.rel_std < 0.0:
                raise PhysicsValidationError(f"{self.parameter}: rel_std ({self.rel_std}) < 0")

        if self.clip_min is not None and self.clip_max is not None and self.clip_min > self.clip_max:
            raise PhysicsValidationError(
                f"{self.parameter}: clip_min ({self.clip_min}) > clip_max ({self.clip_max})"
            )
        return self


class QuantileStats(BaseModel):
    """Summary statistics over finite Monte Carlo realizations."""

    model_config = ConfigDict(extra="forbid")

    p5: float
    p50: float
    p95: float
    mean: float
    std: float
    min_val: float
    max_val: float
    valid_count: int


class MonteCarloSummary(BaseModel):
    """Structured Monte Carlo output summary."""

    model_config = ConfigDict(extra="forbid")

    config_name: str
    caliber: Literal["limit", "bom"]
    mode: FidelityLevel
    n_samples: int
    seed: int
    elapsed_s: float
    voltage_collapse_count: int
    voltage_collapse_rate: float
    redline_pass_count: int
    redline_pass_rate: float
    p95_redline_passed: bool
    redline_pass_rates: dict[str, float] = Field(default_factory=dict)
    kpis: dict[str, QuantileStats] = Field(default_factory=dict)
    distributions: list[DistributionSpec] = Field(default_factory=list)


def _estimate_epoxy_coating_mass_kg(spec: AircraftSpec) -> float:
    """Estimate nominal epoxy/coating mass for ±25% uncertainty without mutating spec."""
    keywords = ("epoxy", "resin", "coat", "glue", "adhesive", "膠", "塗層")
    matched = 0.0
    for item in spec.bom_items:
        hay = f"{item.name} {item.category}".lower()
        if any(kw in hay for kw in keywords):
            matched += item.measured_mass_kg if item.measured_mass_kg is not None else item.est_mass_kg
    if matched > 0.0:
        return float(matched)

    geom = compute_geometry(
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        taper_ratio=spec.wing.taper_ratio,
        ht_ratio=spec.wing.ht_ratio,
        tc_ratio=spec.airfoil.thickness_ratio,
        eff_mask_m=spec.wing.eff_mask_m,
        volume_h=spec.tail.volume_h,
        volume_v=spec.tail.volume_v,
        arm_h_m=spec.tail.arm_h_m,
        arm_v_m=spec.tail.arm_v_m,
        tail_type=spec.tail.tail_type,
        v_tail_dihedral_deg=spec.tail.v_tail_dihedral_deg,
        winglet_area_m2=spec.tail.winglet_area_m2,
    )
    mass_cg = compute_mass_cg(spec, geom, caliber="limit")
    return max(0.05, 0.15 * float(mass_cg["m_wing_kg"]))


def default_mc_distributions(spec: AircraftSpec) -> list[DistributionSpec]:
    """Default 5-factor environmental + manufacturing noise distributions."""
    m_epoxy = _estimate_epoxy_coating_mass_kg(spec)
    epoxy_delta = 0.25 * m_epoxy
    return [
        DistributionSpec(
            parameter="temperature_c",
            dist_type="uniform",
            low=15.0,
            high=35.0,
        ),
        DistributionSpec(
            parameter="relative_humidity_pct",
            dist_type="uniform",
            low=50.0,
            high=90.0,
        ),
        DistributionSpec(
            parameter="cardboard_scale",
            dist_type="uniform",
            low=0.90,
            high=1.10,
        ),
        DistributionSpec(
            parameter="oew_delta_kg",
            dist_type="uniform",
            low=-epoxy_delta,
            high=epoxy_delta,
        ),
        DistributionSpec(
            parameter="eta_tot_scale",
            dist_type="uniform",
            low=0.92,
            high=1.08,
        ),
    ]


def _sample_distribution(
    rng: np.random.Generator,
    d: DistributionSpec,
    n_samples: int,
) -> np.ndarray:
    if d.dist_type == "uniform":
        assert d.low is not None and d.high is not None
        if d.low == d.high:
            arr = np.full(n_samples, float(d.low), dtype=np.float64)
        else:
            arr = rng.uniform(d.low, d.high, size=n_samples).astype(np.float64)
    elif d.dist_type == "normal":
        assert d.mean is not None and d.std is not None
        if d.std == 0.0:
            arr = np.full(n_samples, float(d.mean), dtype=np.float64)
        else:
            arr = rng.normal(d.mean, d.std, size=n_samples).astype(np.float64)
    elif d.dist_type == "triangular":
        assert d.low is not None and d.mode is not None and d.high is not None
        arr = rng.triangular(d.low, d.mode, d.high, size=n_samples).astype(np.float64)
    elif d.dist_type == "rel_uniform":
        assert d.rel_half_width is not None
        center = 1.0 if d.mean is None else float(d.mean)
        hw = abs(center) * d.rel_half_width if center != 0.0 else d.rel_half_width
        arr = rng.uniform(center - hw, center + hw, size=n_samples).astype(np.float64)
    elif d.dist_type == "rel_normal":
        assert d.rel_std is not None
        center = 1.0 if d.mean is None else float(d.mean)
        std = abs(center) * d.rel_std if center != 0.0 else d.rel_std
        arr = rng.normal(center, std, size=n_samples).astype(np.float64)
    else:
        raise PhysicsValidationError(f"Unsupported distribution type: {d.dist_type}")

    if d.clip_min is not None:
        arr = np.maximum(arr, d.clip_min)
    if d.clip_max is not None:
        arr = np.minimum(arr, d.clip_max)
    return arr


def evaluate_batch_hard_redlines(
    spec: AircraftSpec,
    batch_res: dict[str, Any],
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Evaluate all 15 locked hard redlines + voltage collapse over vectorized solve_batch output."""
    m = spec.mission
    is_tailless = spec.tail.tail_type == "tailless"
    is_rigid_skin = spec.structure.skin_mode == "composite_or_rigid"
    sm_c1_lo, sm_c1_hi = (0.05, 0.12) if is_tailless else (0.08, 0.15)
    sm_c3_lo, sm_c3_hi = (0.05, 0.15) if is_tailless else (0.08, 0.18)

    collapsed = np.atleast_1d(np.asarray(batch_res["voltage_collapse"], dtype=bool))
    n = collapsed.shape[0]

    def _vec(key: str) -> np.ndarray:
        return np.broadcast_to(np.asarray(batch_res[key], dtype=np.float64), (n,))

    checks: dict[str, np.ndarray] = {
        "OEW": _vec("oew_kg") <= m.oew_max_kg,
        "MTOW": _vec("w_act_kg") <= m.mtow_limit_kg,
        "V_s": _vec("v_stall_ms") <= m.v_stall_req_ms,
        "SM_C1": (_vec("sm_c1") >= sm_c1_lo) & (_vec("sm_c1") <= sm_c1_hi),
        "SM_C3": (_vec("sm_c3") >= sm_c3_lo) & (_vec("sm_c3") <= sm_c3_hi),
        "SF_spar": _vec("sf_spar") >= 2.0,
        "SF_buck": _vec("sf_buck") >= 1.50,
        "theta_boom": np.ones(n, dtype=bool) if is_tailless else (_vec("theta_boom_deg") <= 2.0),
        "SF_boom": np.ones(n, dtype=bool) if is_tailless else (_vec("sf_boom") >= 2.0),
        "SF_joints": _vec("sf_joints") >= 2.0,
        "F_rail": _vec("f_rail_n") <= spec.joints.rail_limit_n,
        "I_sag,pk": (~collapsed) & (_vec("i_sag_pk_a") <= spec.battery.i_max_a),
        "t_real": (~collapsed)
        & np.isfinite(_vec("t_real_min"))
        & (_vec("t_real_min") >= m.endurance_req_min),
    }
    if is_rigid_skin:
        checks["SF_skin,rigid"] = _vec("sf_skin_80") >= 2.0
        checks["SF_skin,90"] = np.ones(n, dtype=bool)
    else:
        checks["SF_skin,80"] = _vec("sf_skin_80") >= 2.0
        checks["SF_skin,90"] = _vec("sf_skin_90") >= 2.0

    overall = ~collapsed
    for mask in checks.values():
        overall = overall & mask
    return overall, checks


def _compute_quantile_stats(arr: np.ndarray) -> QuantileStats:
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return QuantileStats(
            p5=float("nan"),
            p50=float("nan"),
            p95=float("nan"),
            mean=float("nan"),
            std=float("nan"),
            min_val=float("nan"),
            max_val=float("nan"),
            valid_count=0,
        )
    p5, p50, p95 = np.percentile(finite, [5.0, 50.0, 95.0])
    return QuantileStats(
        p5=float(p5),
        p50=float(p50),
        p95=float(p95),
        mean=float(np.mean(finite)),
        std=float(np.std(finite, ddof=0)),
        min_val=float(np.min(finite)),
        max_val=float(np.max(finite)),
        valid_count=int(finite.size),
    )


def run_monte_carlo(
    spec: AircraftSpec,
    *,
    n_samples: int = 5000,
    seed: int = 42,
    mode: FidelityLevel = "L1",
    caliber: Literal["limit", "bom"] = "limit",
    distributions: list[DistributionSpec] | None = None,
    return_samples: bool = False,
) -> MonteCarloSummary | tuple[MonteCarloSummary, dict[str, np.ndarray]]:
    """Run reproducible vectorized Monte Carlo simulation over AircraftSpec."""
    if not isinstance(n_samples, int) or n_samples < 1:
        raise PhysicsValidationError(f"n_samples must be an integer >= 1, got {n_samples}")
    if not isinstance(seed, int):
        raise PhysicsValidationError(f"seed must be an integer, got {type(seed).__name__}")

    dists = list(default_mc_distributions(spec) if distributions is None else distributions)
    rng = np.random.Generator(np.random.PCG64(seed))

    t0 = time.perf_counter()
    overrides: dict[str, np.ndarray | float] = {}
    for d in dists:
        overrides[d.parameter] = _sample_distribution(rng, d, n_samples)

    if not overrides:
        # Ensure batch shape (n_samples,) even if empty distribution list was passed
        overrides["temperature_c"] = np.full(n_samples, spec.mission.temperature_c, dtype=np.float64)

    batch_res = solve_batch(
        spec,
        overrides=overrides,
        mode=mode,
        caliber=caliber,
        raise_on_collapse=False,
    )

    overall_pass, per_check = evaluate_batch_hard_redlines(spec, batch_res)
    collapsed = np.asarray(batch_res["voltage_collapse"], dtype=bool)
    collapse_count = int(np.sum(collapsed))
    pass_count = int(np.sum(overall_pass))
    pass_rate = float(pass_count / n_samples)

    kpis: dict[str, QuantileStats] = {}
    for key, val in batch_res.items():
        if key == "voltage_collapse":
            continue
        arr = np.asarray(val, dtype=np.float64)
        kpis[key] = _compute_quantile_stats(arr)

    redline_pass_rates = {sym: float(np.mean(mask)) for sym, mask in per_check.items()}
    elapsed = time.perf_counter() - t0

    summary = MonteCarloSummary(
        config_name=spec.name,
        caliber=caliber,
        mode=mode,
        n_samples=n_samples,
        seed=seed,
        elapsed_s=float(elapsed),
        voltage_collapse_count=collapse_count,
        voltage_collapse_rate=float(collapse_count / n_samples),
        redline_pass_count=pass_count,
        redline_pass_rate=pass_rate,
        p95_redline_passed=bool(pass_rate >= 0.95),
        redline_pass_rates=redline_pass_rates,
        kpis=kpis,
        distributions=dists,
    )
    if return_samples:
        return summary, batch_res
    return summary
