"""Zero-LGPL pure-NumPy NSGA-II multi-objective optimizer with INFEASIBLE frontier fallback."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.solver import solve_batch
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel

_VAR_ALIASES: dict[str, str] = {
    "wing.span_m": "span_m",
    "wing.aspect_ratio": "aspect_ratio",
    "wing.taper_ratio": "taper_ratio",
    "wing.rib_spacing_m": "rib_spacing_m",
    "mission.v_cruise_ms": "v_cruise_ms",
    "mission.temperature_c": "temperature_c",
    "mission.relative_humidity_pct": "relative_humidity_pct",
    "structure.spar_od_m": "spar_od_m",
    "structure.spar_thickness_m": "spar_thickness_m",
    "structure.boom_od_m": "boom_od_m",
    "tail.volume_h": "volume_h",
    "battery.capacity_ah": "capacity_ah",
    "airfoil.f_rough": "f_rough",
}

_POSITIVE_DESIGN_VARS: frozenset[str] = frozenset(
    {
        "span_m",
        "aspect_ratio",
        "taper_ratio",
        "v_cruise_ms",
        "rib_spacing_m",
        "spar_od_m",
        "spar_od_mm",
        "spar_thickness_m",
        "boom_od_m",
        "boom_od_mm",
        "volume_h",
        "capacity_ah",
        "dcir_ohm",
    }
)

_SUPPORTED_PARETO_VARS: frozenset[str] = frozenset(
    {
        "span_m",
        "aspect_ratio",
        "taper_ratio",
        "v_cruise_ms",
        "rib_spacing_m",
        "spar_od_m",
        "spar_od_mm",
        "spar_thickness_m",
        "boom_od_m",
        "boom_od_mm",
        "volume_h",
        "capacity_ah",
        "oew_delta_kg",
        "f_rough",
    }
)

_HARD_CONSTRAINT_NAMES: tuple[str, ...] = (
    "OEW",
    "MTOW",
    "V_s",
    "SM_C1_low",
    "SM_C1_high",
    "SM_C3_low",
    "SM_C3_high",
    "SF_spar",
    "SF_buck",
    "theta_boom",
    "SF_boom",
    "SF_skin,80",
    "SF_skin,90",
    "SF_joints",
    "F_rail",
    "I_sag,pk",
    "t_real",
    "voltage_collapse",
)


class DesignVariableSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    low: float
    high: float

    @model_validator(mode="after")
    def _validate(self) -> DesignVariableSpec:
        canon = _VAR_ALIASES.get(self.name, self.name)
        if canon not in _SUPPORTED_PARETO_VARS:
            raise PhysicsValidationError(f"Unsupported Pareto design variable '{self.name}'")
        lo = float(self.low)
        hi = float(self.high)
        if not (math.isfinite(lo) and math.isfinite(hi)):
            raise PhysicsValidationError(f"DesignVariableSpec({self.name}) bounds must be finite")
        if lo > hi:
            raise PhysicsValidationError(
                f"DesignVariableSpec({self.name}): low ({lo}) > high ({hi})"
            )
        if canon in _POSITIVE_DESIGN_VARS and lo <= 0.0:
            raise PhysicsValidationError(
                f"DesignVariableSpec({self.name}) must have low > 0, got {lo}"
            )
        if canon == "taper_ratio" and hi > 1.0:
            raise PhysicsValidationError(f"taper_ratio high ({hi}) must be <= 1.0")
        return self


class ObjectiveSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kpi: str
    sense: Literal["maximize", "minimize"] = "maximize"


class ParetoCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    design_vars: dict[str, float]
    objectives: dict[str, float]
    kpis: dict[str, float]
    total_violation: float
    violated_constraints: list[str] = Field(default_factory=list)
    feasible: bool
    rank: int
    crowding_distance: float


class ParetoResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["FEASIBLE", "INFEASIBLE"]
    config_name: str
    caliber: Literal["limit", "bom"]
    mode: FidelityLevel
    seed: int
    pop_size: int
    n_generations: int
    feasible_count: int
    bottleneck_constraint: str | None = None
    constraint_violation_summary: dict[str, dict[str, float]] = Field(default_factory=dict)
    variables: list[DesignVariableSpec]
    objectives: list[ObjectiveSpec]
    frontier: list[ParetoCandidate]


def default_design_variables(spec: AircraftSpec) -> list[DesignVariableSpec]:
    """Bounded conceptual/sizing design variables centered around spec."""
    b = spec.wing.span_m
    ar = spec.wing.aspect_ratio
    lam = spec.wing.taper_ratio
    vcr = spec.mission.v_cruise_ms
    v_stall_req = spec.mission.v_stall_req_ms
    stall_floor = (
        v_stall_req * 1.02
        if v_stall_req * 1.02 < vcr
        else 0.5 * (v_stall_req + vcr)
    )
    rib = spec.wing.rib_spacing_m
    spar_od_mm = spec.structure.spar_od_m * 1000.0
    min_od_mm = max(8.0, 2.5 * spec.structure.spar_thickness_m * 1000.0)
    boom_od_mm = spec.structure.boom_od_m * 1000.0
    min_boom_mm = max(8.0, 2.5 * spec.structure.boom_thickness_m * 1000.0)
    vh = spec.tail.volume_h

    vars_list = [
        DesignVariableSpec(
            name="span_m",
            low=min(b, max(0.8, 0.75 * b)),
            high=max(b, min(4.0, 1.35 * b)),
        ),
        DesignVariableSpec(
            name="aspect_ratio",
            low=min(ar, max(3.5, 0.75 * ar)),
            high=max(ar, min(10.0, 1.40 * ar)),
        ),
        DesignVariableSpec(
            name="taper_ratio",
            low=min(lam, max(0.40, lam - 0.20)),
            high=max(lam, min(1.0, lam + 0.20)),
        ),
        DesignVariableSpec(
            name="v_cruise_ms",
            low=min(vcr, max(13.0, 0.75 * vcr, stall_floor)),
            high=max(vcr, min(30.0, 1.30 * vcr)),
        ),
        DesignVariableSpec(
            name="rib_spacing_m",
            low=min(rib, max(0.06, 0.50 * rib)),
            high=max(rib, min(0.25, 1.50 * rib)),
        ),
        DesignVariableSpec(
            name="spar_od_mm",
            low=min(spar_od_mm, max(min_od_mm, 0.75 * spar_od_mm)),
            high=max(spar_od_mm, max(min_od_mm + 4.0, 1.60 * spar_od_mm)),
        ),
    ]
    if spec.tail.tail_type != "tailless":
        vars_list.extend(
            [
                DesignVariableSpec(
                    name="boom_od_mm",
                    low=min(boom_od_mm, max(min_boom_mm, 0.75 * boom_od_mm)),
                    high=max(boom_od_mm, max(min_boom_mm + 4.0, 1.75 * boom_od_mm)),
                ),
                DesignVariableSpec(
                    name="volume_h",
                    low=min(vh, max(0.25, 0.65 * vh)),
                    high=max(vh, min(0.80, 1.35 * vh)),
                ),
            ]
        )
    return vars_list


def default_objectives() -> list[ObjectiveSpec]:
    return [
        ObjectiveSpec(kpi="t_real_min", sense="maximize"),
        ObjectiveSpec(kpi="oew_kg", sense="minimize"),
        ObjectiveSpec(kpi="sf_spar", sense="maximize"),
    ]


def _evaluate_population(
    spec: AircraftSpec,
    pop_x: np.ndarray,
    variables: list[DesignVariableSpec],
    objectives: list[ObjectiveSpec],
    mode: FidelityLevel,
    caliber: Literal["limit", "bom"],
) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Evaluate (P, D) population via vectorized solve_batch."""
    n_pop = pop_x.shape[0]
    var_names = [_VAR_ALIASES.get(v.name, v.name) for v in variables]
    overrides: dict[str, np.ndarray] = {}
    for j, vname in enumerate(var_names):
        col = pop_x[:, j].astype(np.float64)
        if vname == "spar_od_mm":
            overrides["spar_od_m"] = col / 1000.0
        elif vname == "boom_od_mm":
            overrides["boom_od_m"] = col / 1000.0
        else:
            overrides[vname] = col

    if not overrides:
        overrides["temperature_c"] = np.full(n_pop, spec.mission.temperature_c, dtype=np.float64)

    if "spar_od_m" in overrides and bool(
        np.any(overrides["spar_od_m"] <= 2.0 * spec.structure.spar_thickness_m)
    ):
        raise PhysicsValidationError("spar_od_m must exceed 2 * spar_thickness_m")
    if "boom_od_m" in overrides and bool(
        np.any(overrides["boom_od_m"] <= 2.0 * spec.structure.boom_thickness_m)
    ):
        raise PhysicsValidationError("boom_od_m must exceed 2 * boom_thickness_m")

    batch_res = solve_batch(
        spec,
        overrides=overrides,
        mode=mode,
        caliber=caliber,
        raise_on_collapse=False,
    )
    for k, v in list(batch_res.items()):
        dtype = bool if k == "voltage_collapse" else np.float64
        batch_res[k] = np.broadcast_to(np.asarray(v, dtype=dtype), (n_pop,)).copy()

    # Build minimized objective matrix F (P, K)
    f_cols: list[np.ndarray] = []
    for obj in objectives:
        if obj.kpi not in batch_res:
            raise PhysicsValidationError(f"Unknown Pareto objective KPI '{obj.kpi}'")
        raw = np.asarray(batch_res[obj.kpi], dtype=np.float64)
        signed = -raw if obj.sense == "maximize" else raw
        # Replace NaN/Inf (e.g. collapsed t_real_min) with large penalty for sorting
        signed = np.where(np.isfinite(signed), signed, 1e9)
        f_cols.append(signed)
    f_mat = np.column_stack(f_cols)

    # Compute normalized hard redline constraint violations g_j(x) >= 0
    m = spec.mission
    collapsed = np.asarray(batch_res["voltage_collapse"], dtype=bool)

    def _le_viol(val: np.ndarray, limit: float) -> np.ndarray:
        denom = max(abs(limit), 1e-9)
        v = np.maximum(0.0, (val - limit) / denom)
        return np.where(np.isfinite(val), v, 100.0)

    def _ge_viol(val: np.ndarray, limit: float) -> np.ndarray:
        denom = max(abs(limit), 1e-9)
        v = np.maximum(0.0, (limit - val) / denom)
        return np.where(np.isfinite(val), v, 100.0)

    is_tailless = spec.tail.tail_type == "tailless"
    is_rigid_skin = spec.structure.skin_mode == "composite_or_rigid"
    sm_c1_lo, sm_c1_hi = (0.05, 0.12) if is_tailless else (0.08, 0.15)
    sm_c3_lo, sm_c3_hi = (0.05, 0.15) if is_tailless else (0.08, 0.18)

    viol_map: dict[str, np.ndarray] = {
        "OEW": _le_viol(np.asarray(batch_res["oew_kg"], dtype=np.float64), m.oew_max_kg),
        "MTOW": _le_viol(np.asarray(batch_res["w_act_kg"], dtype=np.float64), m.mtow_limit_kg),
        "V_s": _le_viol(np.asarray(batch_res["v_stall_ms"], dtype=np.float64), m.v_stall_req_ms),
        "SM_C1_low": _ge_viol(np.asarray(batch_res["sm_c1"], dtype=np.float64), sm_c1_lo),
        "SM_C1_high": _le_viol(np.asarray(batch_res["sm_c1"], dtype=np.float64), sm_c1_hi),
        "SM_C3_low": _ge_viol(np.asarray(batch_res["sm_c3"], dtype=np.float64), sm_c3_lo),
        "SM_C3_high": _le_viol(np.asarray(batch_res["sm_c3"], dtype=np.float64), sm_c3_hi),
        "SF_spar": _ge_viol(np.asarray(batch_res["sf_spar"], dtype=np.float64), 2.0),
        "SF_buck": _ge_viol(np.asarray(batch_res["sf_buck"], dtype=np.float64), 1.50),
        "theta_boom": (
            np.zeros(n_pop, dtype=np.float64)
            if is_tailless
            else _le_viol(np.asarray(batch_res["theta_boom_deg"], dtype=np.float64), 2.0)
        ),
        "SF_boom": (
            np.zeros(n_pop, dtype=np.float64)
            if is_tailless
            else _ge_viol(np.asarray(batch_res["sf_boom"], dtype=np.float64), 2.0)
        ),
        "SF_skin,80": _ge_viol(np.asarray(batch_res["sf_skin_80"], dtype=np.float64), 2.0),
        "SF_skin,90": (
            np.zeros(n_pop, dtype=np.float64)
            if is_rigid_skin
            else _ge_viol(np.asarray(batch_res["sf_skin_90"], dtype=np.float64), 2.0)
        ),
        "SF_joints": _ge_viol(np.asarray(batch_res["sf_joints"], dtype=np.float64), 2.0),
        "F_rail": _le_viol(np.asarray(batch_res["f_rail_n"], dtype=np.float64), spec.joints.rail_limit_n),
        "I_sag,pk": _le_viol(np.asarray(batch_res["i_sag_pk_a"], dtype=np.float64), spec.battery.i_max_a),
        "t_real": _ge_viol(np.asarray(batch_res["t_real_min"], dtype=np.float64), m.endurance_req_min),
        "voltage_collapse": np.where(collapsed, 100.0, 0.0),
    }

    total_cv = np.zeros(n_pop, dtype=np.float64)
    for arr_v in viol_map.values():
        total_cv += arr_v

    return f_mat, total_cv, viol_map, batch_res


def _fast_non_dominated_sort(f_mat: np.ndarray, total_cv: np.ndarray) -> tuple[list[list[int]], np.ndarray]:
    """Deb's constrained fast non-dominated sorting in pure NumPy."""
    n = f_mat.shape[0]
    feas = total_cv <= 0.0

    # Pairwise dominance matrix dom[p, q] == True iff p constrained-dominates q
    feas_p = feas[:, None]
    feas_q = feas[None, :]

    both_feas = feas_p & feas_q
    both_infeas = (~feas_p) & (~feas_q)

    f_le = np.all(f_mat[:, None, :] <= f_mat[None, :, :], axis=2)
    f_lt = np.any(f_mat[:, None, :] < f_mat[None, :, :], axis=2)
    pareto_dom = both_feas & f_le & f_lt

    feas_over_infeas = feas_p & (~feas_q)
    cv_dom = both_infeas & (total_cv[:, None] < total_cv[None, :])

    dom = pareto_dom | feas_over_infeas | cv_dom
    np.fill_diagonal(dom, False)

    dom_count = np.sum(dom, axis=0)
    fronts: list[list[int]] = []
    ranks = np.full(n, n, dtype=int)

    current = np.where(dom_count == 0)[0].tolist()
    rank_idx = 0
    while current:
        fronts.append(current)
        for p in current:
            ranks[p] = rank_idx
        next_front: list[int] = []
        # Subtract domination from current front
        dominated_by_curr = np.sum(dom[current, :], axis=0)
        dom_count = dom_count - dominated_by_curr
        # Mark already ranked so they are not re-added
        for p in current:
            dom_count[p] = -1
        next_front = np.where(dom_count == 0)[0].tolist()
        current = next_front
        rank_idx += 1

    return fronts, ranks


def _crowding_distance(f_mat: np.ndarray, fronts: list[list[int]]) -> np.ndarray:
    n, k_obj = f_mat.shape
    crowd = np.zeros(n, dtype=np.float64)
    for front in fronts:
        m = len(front)
        if m == 0:
            continue
        if m <= 2:
            for idx in front:
                crowd[idx] = float("inf")
            continue
        f_idx = np.asarray(front, dtype=int)
        for k in range(k_obj):
            vals = f_mat[f_idx, k]
            order = np.argsort(vals)
            sorted_idx = f_idx[order]
            crowd[sorted_idx[0]] = float("inf")
            crowd[sorted_idx[-1]] = float("inf")
            v_min = vals[order[0]]
            v_max = vals[order[-1]]
            span = v_max - v_min
            if span <= 1e-15:
                continue
            for pos in range(1, m - 1):
                if math.isfinite(crowd[sorted_idx[pos]]):
                    crowd[sorted_idx[pos]] += (vals[order[pos + 1]] - vals[order[pos - 1]]) / span
    return crowd


def _sbx_and_poly_mutate(
    rng: np.random.Generator,
    parents: np.ndarray,
    lows: np.ndarray,
    highs: np.ndarray,
    eta_c: float = 15.0,
    eta_m: float = 20.0,
    pc: float = 0.9,
) -> np.ndarray:
    """Simulated binary crossover (SBX) + polynomial mutation bounded in [lows, highs]."""
    n_pop, n_dim = parents.shape
    offspring = parents.copy()
    pm = 1.0 / float(n_dim)

    for i in range(0, n_pop - 1, 2):
        if rng.random() <= pc:
            p1 = offspring[i].copy()
            p2 = offspring[i + 1].copy()
            for j in range(n_dim):
                if rng.random() <= 0.5 and abs(p1[j] - p2[j]) > 1e-14:
                    y1 = min(p1[j], p2[j])
                    y2 = max(p1[j], p2[j])
                    yl = lows[j]
                    yu = highs[j]
                    if yu - yl <= 1e-15:
                        continue
                    rand = rng.random()
                    beta = 1.0 + (2.0 * (y1 - yl) / (y2 - y1))
                    alpha = 2.0 - beta ** (-(eta_c + 1.0))
                    if rand <= 1.0 / alpha:
                        beta_q = (rand * alpha) ** (1.0 / (eta_c + 1.0))
                    else:
                        beta_q = (1.0 / (2.0 - rand * alpha)) ** (1.0 / (eta_c + 1.0))
                    c1 = 0.5 * ((y1 + y2) - beta_q * (y2 - y1))

                    beta = 1.0 + (2.0 * (yu - y2) / (y2 - y1))
                    alpha = 2.0 - beta ** (-(eta_c + 1.0))
                    if rand <= 1.0 / alpha:
                        beta_q = (rand * alpha) ** (1.0 / (eta_c + 1.0))
                    else:
                        beta_q = (1.0 / (2.0 - rand * alpha)) ** (1.0 / (eta_c + 1.0))
                    c2 = 0.5 * ((y1 + y2) + beta_q * (y2 - y1))

                    c1 = float(np.clip(c1, yl, yu))
                    c2 = float(np.clip(c2, yl, yu))
                    if rng.random() <= 0.5:
                        offspring[i, j] = c2
                        offspring[i + 1, j] = c1
                    else:
                        offspring[i, j] = c1
                        offspring[i + 1, j] = c2

    # Polynomial mutation
    for i in range(n_pop):
        for j in range(n_dim):
            if rng.random() <= pm:
                y = offspring[i, j]
                yl = lows[j]
                yu = highs[j]
                span = yu - yl
                if span <= 1e-15:
                    continue
                delta1 = (y - yl) / span
                delta2 = (yu - y) / span
                rand = rng.random()
                mut_pow = 1.0 / (eta_m + 1.0)
                if rand < 0.5:
                    xy = 1.0 - delta1
                    val = 2.0 * rand + (1.0 - 2.0 * rand) * (xy ** (eta_m + 1.0))
                    delta_q = (val**mut_pow) - 1.0
                else:
                    xy = 1.0 - delta2
                    val = 2.0 * (1.0 - rand) + 2.0 * (rand - 0.5) * (xy ** (eta_m + 1.0))
                    delta_q = 1.0 - (val**mut_pow)
                offspring[i, j] = float(np.clip(y + delta_q * span, yl, yu))

    return offspring


def _tournament_select(
    rng: np.random.Generator,
    ranks: np.ndarray,
    crowd: np.ndarray,
    n_select: int,
) -> np.ndarray:
    n_pop = ranks.shape[0]
    selected = np.empty(n_select, dtype=int)
    for k in range(n_select):
        a = int(rng.integers(0, n_pop))
        b = int(rng.integers(0, n_pop))
        if ranks[a] < ranks[b]:
            selected[k] = a
        elif ranks[b] < ranks[a]:
            selected[k] = b
        elif crowd[a] >= crowd[b]:
            selected[k] = a
        else:
            selected[k] = b
    return selected


def run_pareto_nsga2(
    spec: AircraftSpec,
    *,
    variables: list[DesignVariableSpec] | None = None,
    objectives: list[ObjectiveSpec] | None = None,
    pop_size: int = 40,
    n_generations: int = 25,
    seed: int = 42,
    mode: FidelityLevel = "L1",
    caliber: Literal["limit", "bom"] = "limit",
) -> ParetoResult:
    """Pure-NumPy NSGA-II multi-objective optimization subject to locked hard redlines."""
    if not isinstance(pop_size, int) or pop_size < 4:
        raise PhysicsValidationError(f"pop_size must be an integer >= 4, got {pop_size}")
    if not isinstance(n_generations, int) or n_generations < 1:
        raise PhysicsValidationError(f"n_generations must be an integer >= 1, got {n_generations}")
    if not isinstance(seed, int):
        raise PhysicsValidationError(f"seed must be an integer, got {type(seed).__name__}")

    vars_spec = default_design_variables(spec) if variables is None else list(variables)
    objs_spec = default_objectives() if objectives is None else list(objectives)
    if not vars_spec:
        raise PhysicsValidationError("Pareto optimization requires at least 1 design variable")
    if not objs_spec:
        raise PhysicsValidationError("Pareto optimization requires at least 1 objective")

    lows = np.array([v.low for v in vars_spec], dtype=np.float64)
    highs = np.array([v.high for v in vars_spec], dtype=np.float64)
    n_dim = len(vars_spec)

    rng = np.random.Generator(np.random.PCG64(seed))

    # Stratified Latin-style initial population + baseline point
    pop_x = rng.uniform(lows, highs, size=(pop_size, n_dim)).astype(np.float64)
    base_vec = []
    for v in vars_spec:
        canon = _VAR_ALIASES.get(v.name, v.name)
        if canon == "span_m":
            base_vec.append(spec.wing.span_m)
        elif canon == "aspect_ratio":
            base_vec.append(spec.wing.aspect_ratio)
        elif canon == "taper_ratio":
            base_vec.append(spec.wing.taper_ratio)
        elif canon == "v_cruise_ms":
            base_vec.append(spec.mission.v_cruise_ms)
        elif canon == "rib_spacing_m":
            base_vec.append(spec.wing.rib_spacing_m)
        elif canon == "spar_od_mm":
            base_vec.append(spec.structure.spar_od_m * 1000.0)
        elif canon == "spar_od_m":
            base_vec.append(spec.structure.spar_od_m)
        elif canon == "boom_od_mm":
            base_vec.append(spec.structure.boom_od_m * 1000.0)
        elif canon == "boom_od_m":
            base_vec.append(spec.structure.boom_od_m)
        elif canon == "volume_h":
            base_vec.append(spec.tail.volume_h)
        elif canon == "capacity_ah":
            base_vec.append(spec.battery.capacity_ah)
        elif canon == "f_rough":
            base_vec.append(spec.airfoil.f_rough)
        else:
            base_vec.append(0.5 * (v.low + v.high))
    pop_x[0] = np.clip(np.asarray(base_vec, dtype=np.float64), lows, highs)

    f_mat, total_cv, viol_map, batch_res = _evaluate_population(
        spec, pop_x, vars_spec, objs_spec, mode, caliber
    )
    fronts, ranks = _fast_non_dominated_sort(f_mat, total_cv)
    crowd = _crowding_distance(f_mat, fronts)

    for _gen in range(n_generations):
        parent_idx = _tournament_select(rng, ranks, crowd, pop_size)
        off_x = _sbx_and_poly_mutate(rng, pop_x[parent_idx], lows, highs)

        comb_x = np.vstack([pop_x, off_x])
        f_off, cv_off, viol_off, batch_off = _evaluate_population(
            spec, off_x, vars_spec, objs_spec, mode, caliber
        )
        comb_f = np.vstack([f_mat, f_off])
        comb_cv = np.concatenate([total_cv, cv_off])
        comb_viol = {k: np.concatenate([viol_map[k], viol_off[k]]) for k in viol_map}
        comb_batch: dict[str, np.ndarray] = {
            k: np.concatenate([np.asarray(batch_res[k]), np.asarray(batch_off[k])])
            for k in batch_res
        }

        comb_fronts, _ = _fast_non_dominated_sort(comb_f, comb_cv)
        comb_crowd = _crowding_distance(comb_f, comb_fronts)

        next_indices: list[int] = []
        for fr in comb_fronts:
            if len(next_indices) + len(fr) <= pop_size:
                next_indices.extend(fr)
            else:
                need = pop_size - len(next_indices)
                fr_sorted = sorted(fr, key=lambda idx: comb_crowd[idx], reverse=True)
                next_indices.extend(fr_sorted[:need])
                break

        idx_arr = np.asarray(next_indices, dtype=int)
        pop_x = comb_x[idx_arr]
        f_mat = comb_f[idx_arr]
        total_cv = comb_cv[idx_arr]
        viol_map = {k: v[idx_arr] for k, v in comb_viol.items()}
        batch_res = {k: v[idx_arr] for k, v in comb_batch.items()}
        fronts, ranks = _fast_non_dominated_sort(f_mat, total_cv)
        crowd = _crowding_distance(f_mat, fronts)

    feasible_mask = total_cv <= 0.0
    feasible_count = int(np.sum(feasible_mask))

    # Build constraint violation summary across final population
    viol_summary: dict[str, dict[str, float]] = {}
    for cname in _HARD_CONSTRAINT_NAMES:
        arr_v = viol_map[cname]
        viol_summary[cname] = {
            "violation_rate": float(np.mean(arr_v > 0.0)),
            "mean_violation": float(np.mean(arr_v)),
            "max_violation": float(np.max(arr_v)),
        }

    def _make_candidate(idx: int) -> ParetoCandidate:
        dvars = {v.name: float(pop_x[idx, j]) for j, v in enumerate(vars_spec)}
        objs_val = {
            o.kpi: (
                float(batch_res[o.kpi][idx])
                if math.isfinite(float(batch_res[o.kpi][idx]))
                else 0.0
            )
            for o in objs_spec
        }
        kpis_out: dict[str, float] = {}
        for k, v in batch_res.items():
            if k == "voltage_collapse":
                kpis_out[k] = 1.0 if bool(v[idx]) else 0.0
            else:
                fv = float(v[idx])
                kpis_out[k] = fv if math.isfinite(fv) else 0.0
        violated = [cname for cname in _HARD_CONSTRAINT_NAMES if viol_map[cname][idx] > 0.0]
        cd = float(crowd[idx]) if math.isfinite(float(crowd[idx])) else 1e9
        return ParetoCandidate(
            design_vars=dvars,
            objectives=objs_val,
            kpis=kpis_out,
            total_violation=float(total_cv[idx]),
            violated_constraints=violated,
            feasible=bool(feasible_mask[idx]),
            rank=int(ranks[idx]),
            crowding_distance=cd,
        )

    def _dedup_indices(indices: list[int]) -> list[int]:
        kept: list[int] = []
        for idx in indices:
            if not any(np.allclose(pop_x[idx], pop_x[k], rtol=0.0, atol=1e-7) for k in kept):
                kept.append(idx)
        return kept

    if feasible_count > 0:
        status: Literal["FEASIBLE", "INFEASIBLE"] = "FEASIBLE"
        rank0_feas = [i for i in fronts[0] if feasible_mask[i]]
        if not rank0_feas:
            rank0_feas = [i for i in range(pop_size) if feasible_mask[i]]
        rank0_feas.sort(key=lambda i: f_mat[i, 0])
        frontier = [_make_candidate(i) for i in _dedup_indices(rank0_feas)]
        bottleneck: str | None = None
    else:
        status = "INFEASIBLE"
        order_cv = sorted(range(pop_size), key=lambda i: (total_cv[i], f_mat[i, 0]))
        frontier = [_make_candidate(i) for i in _dedup_indices(order_cv)]
        bottleneck = max(
            _HARD_CONSTRAINT_NAMES,
            key=lambda c: (viol_summary[c]["violation_rate"], viol_summary[c]["mean_violation"]),
        )

    return ParetoResult(
        status=status,
        config_name=spec.name,
        caliber=caliber,
        mode=mode,
        seed=seed,
        pop_size=pop_size,
        n_generations=n_generations,
        feasible_count=feasible_count,
        bottleneck_constraint=bottleneck,
        constraint_violation_summary=viol_summary,
        variables=vars_spec,
        objectives=objs_spec,
        frontier=frontier,
    )
