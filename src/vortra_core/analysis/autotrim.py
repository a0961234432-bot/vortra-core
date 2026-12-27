"""Level 2 6-lever Auto-Trim engine with coupled-domain projection and bottleneck attribution."""

from __future__ import annotations

import contextlib
import math
import time
from typing import Any, Literal

import numpy as np
from scipy.optimize import minimize

from vortra_core.exceptions import PhysicsDomainError, PhysicsValidationError
from vortra_core.physics.solver import _solve_single_core, solve_single
from vortra_core.schema.aircraft import AircraftSpec, StructureSpec, TailSpec, WingSpec
from vortra_core.schema.autotrim import (
    AutoTrimRequest,
    AutoTrimResult,
    BottleneckAttribution,
    SpecFieldDiff,
)
from vortra_core.schema.redlines import RedlineCheck
from vortra_core.schema.results import SolveBundle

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

_LEVER_REDLINE_HINTS: dict[str, tuple[str, ...]] = {
    "wing.span_m": ("V_s", "OEW", "MTOW", "SF_spar", "t_real", "SM_C1", "SM_C3"),
    "wing.aspect_ratio": ("V_s", "t_real", "SF_skin,80", "SF_skin,90", "SF_skin,rigid", "SF_spar"),
    "wing.x_spar_m": ("SM_C1", "SM_C3"),
    "tail.volume_h": ("SM_C1", "SM_C3", "theta_boom", "SF_boom"),
    "structure.spar_od_m": ("SF_spar", "SF_buck", "OEW", "MTOW"),
    "structure.spar_thickness_m": ("SF_spar", "SF_buck", "SF_joints", "OEW", "MTOW"),
}

_HARDWARE_UNLOCK_HINTS: dict[str, str] = {
    "OEW": "mission.oew_max_kg, fixed fuselage/avionics/battery mass, or locked structural levers",
    "MTOW": "mission.mtow_limit_kg, mission.payload_kg, or fixed battery/airframe mass",
    "V_s": "mission.v_stall_req_ms, airfoil.cl_max_2d, flap.delta_cl_max, or locked wing levers",
    "SM_C1": "mission.payload_x_m, battery/BOM x_arm_m, or locked wing.x_spar_m / tail.volume_h",
    "SM_C3": "avionics/battery x_arm_m, or locked wing.x_spar_m / tail.volume_h",
    "SF_spar": "structure.spar_xc_pa, structure.n_lim_pos, or locked spar_od_m / spar_thickness_m",
    "SF_buck": "structure.spar_k_hoop, or locked spar_od_m / spar_thickness_m",
    "theta_boom": "structure.boom_od_m, structure.boom_thickness_m, structure.boom_g_pa (outside 6-lever whitelist)",
    "SF_boom": "structure.boom_od_m, structure.boom_thickness_m, structure.boom_sig_pa (outside 6-lever whitelist)",
    "SF_skin,80": "wing.rib_spacing_m, cardboard.coating_factor, or locked wing.aspect_ratio",
    "SF_skin,90": "wing.rib_spacing_m, cardboard.coating_factor, or locked wing.aspect_ratio",
    "SF_skin,rigid": "rigid_skin.t_skin_m, rigid_skin.tau_allow_pa, or wing.rib_spacing_m",
    "SF_joints": "joints.n_bolts, joints.t_joint_m, joints.cfpetg_lug_area_m2",
    "F_rail": "mission.payload_kg, joints.landing_load_g, or joints.rail_limit_n",
    "I_sag,pk": "battery.dcir_ohm, battery.i_max_a, or propulsion.go_around_thrust_factor",
    "t_real": "battery.capacity_ah, mission.endurance_req_min, mission.v_cruise_ms, or propulsion efficiency",
}


class _BudgetExhaustedError(Exception):
    """Internal control-flow signal raised when max_evals or soft timeout_s is reached."""


def _safe_float(val: float) -> float:
    return float(val) if math.isfinite(val) else 0.0


def _sanitize_nested(obj: Any) -> tuple[Any, bool]:
    if isinstance(obj, float):
        if math.isfinite(obj):
            return obj, False
        return 0.0, True
    if isinstance(obj, dict):
        changed = False
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            sv, c = _sanitize_nested(v)
            out[k] = sv
            changed = changed or c
        return out, changed
    if isinstance(obj, list):
        changed = False
        out_list: list[Any] = []
        for item in obj:
            sv, c = _sanitize_nested(item)
            out_list.append(sv)
            changed = changed or c
        return out_list, changed
    return obj, False


def _sanitize_bundle(bundle: SolveBundle) -> SolveBundle:
    raw = bundle.model_dump()
    clean, changed = _sanitize_nested(raw)
    if not changed:
        return bundle
    return SolveBundle.model_validate(clean)


def _get_lever(spec: AircraftSpec, field: str) -> float:
    section, attr = field.split(".", 1)
    return float(getattr(getattr(spec, section), attr))


def _build_candidate_spec(
    base_spec: AircraftSpec,
    updates: dict[str, float],
) -> AircraftSpec:
    """Apply lever updates safely without order-dependent validate_assignment collisions."""
    wing_upd: dict[str, float] = {}
    tail_upd: dict[str, float] = {}
    struct_upd: dict[str, float] = {}

    for field, val in updates.items():
        if not math.isfinite(val):
            raise PhysicsValidationError(f"Non-finite candidate value for {field}: {val}")
        section, attr = field.split(".", 1)
        if section == "wing":
            wing_upd[attr] = float(val)
        elif section == "tail":
            tail_upd[attr] = float(val)
        elif section == "structure":
            struct_upd[attr] = float(val)

    cand_updates: dict[str, Any] = {}
    if wing_upd:
        wing_data = base_spec.wing.model_dump()
        wing_data.update(wing_upd)
        cand_updates["wing"] = WingSpec.model_validate(wing_data)
    if tail_upd:
        tail_data = base_spec.tail.model_dump()
        tail_data.update(tail_upd)
        cand_updates["tail"] = TailSpec.model_validate(tail_data)
    if struct_upd:
        struct_data = base_spec.structure.model_dump()
        struct_data.update(struct_upd)
        cand_updates["structure"] = StructureSpec.model_validate(struct_data)

    cand = base_spec.model_copy(update=cand_updates)
    if cand.structure.y_boom_m is not None and cand.structure.y_boom_m >= 0.5 * cand.wing.span_m:
        raise PhysicsValidationError(
            f"structure.y_boom_m ({cand.structure.y_boom_m}) must be < 0.5 * wing.span_m ({0.5 * cand.wing.span_m})"
        )
    return cand


def _check_scale(check: RedlineCheck) -> float:
    th = check.threshold.strip()
    if th.startswith("[") and th.endswith("]") and "," in th:
        parts = th[1:-1].split(",", 1)
        try:
            lo = float(parts[0].strip())
            hi = float(parts[1].strip())
            return max(0.5 * abs(hi - lo), 1e-6)
        except ValueError:
            return 1.0
    for prefix in (">=", "<="):
        if th.startswith(prefix):
            try:
                lim = float(th[len(prefix) :].strip())
                return max(abs(lim), 1e-6)
            except ValueError:
                return 1.0
    return 1.0


def _check_normalized_violation(check: RedlineCheck, voltage_collapse: bool) -> float:
    if check.passed:
        return 0.0
    scale = _check_scale(check)
    margin = check.margin if math.isfinite(check.margin) else -scale * 10.0
    deficit = max(0.0, -margin)
    norm = deficit / scale
    if check.symbol == "t_real" and voltage_collapse:
        norm += 1.0
    return float(norm)


def _bundle_violation(bundle: SolveBundle) -> float:
    v_list = [
        _check_normalized_violation(chk, bundle.propulsion.voltage_collapse)
        for chk in bundle.redlines.hard_checks
        if not chk.passed
    ]
    total = float(sum(v * v for v in v_list) + 10.0 * sum(v_list))
    if bundle.propulsion.voltage_collapse:
        total += 10.0
    return total if math.isfinite(total) else 1e6


def _compute_lever_bounds(
    spec: AircraftSpec,
    active_levers: list[str],
) -> dict[str, tuple[float, float]]:
    active_set = set(active_levers)
    bounds: dict[str, tuple[float, float]] = {}

    b0 = spec.wing.span_m
    y_boom_min = (2.0 * spec.structure.y_boom_m + 1e-3) if spec.structure.y_boom_m is not None else 0.0
    min_geom_b = max(0.5, spec.wing.eff_mask_m + 1e-3, 2.0 * spec.wing.y_batt_m + 1e-4, y_boom_min)
    b_lo = min(b0, max(min_geom_b, 0.55 * b0))
    b_hi = max(b0, min(6.0, 2.0 * b0))
    if b_hi <= b_lo:
        b_hi = b_lo + 1e-3
    bounds["wing.span_m"] = (b_lo, b_hi)

    ar0 = spec.wing.aspect_ratio
    ar_lo = min(ar0, max(2.5, 0.50 * ar0))
    ar_hi = max(ar0, min(16.0, 1.80 * ar0))
    if ar_hi <= ar_lo:
        ar_hi = ar_lo + 1e-3
    bounds["wing.aspect_ratio"] = (ar_lo, ar_hi)

    x0 = spec.wing.x_spar_m
    fuse_len = spec.fuselage.length_m
    x_lo = min(x0, max(0.02, x0 - 0.35 * fuse_len, 0.08 * fuse_len))
    x_hi = max(x0, min(0.95 * fuse_len, x0 + 0.35 * fuse_len))
    if x_hi <= x_lo:
        x_hi = x_lo + 1e-3
    bounds["wing.x_spar_m"] = (x_lo, x_hi)

    vh0 = spec.tail.volume_h
    vh_lo = min(vh0, max(0.15, 0.40 * vh0))
    vh_hi = max(vh0, min(1.50, 2.00 * vh0))
    if vh_hi <= vh_lo:
        vh_hi = vh_lo + 1e-3
    bounds["tail.volume_h"] = (vh_lo, vh_hi)

    od0 = spec.structure.spar_od_m
    t_fixed = spec.structure.spar_thickness_m if "structure.spar_thickness_m" not in active_set else 0.0
    min_od = max(0.008, (t_fixed / 0.449) if t_fixed > 0.0 else 2.25 * spec.structure.spar_thickness_m)
    od_lo = min(od0, max(min_od, 0.60 * od0))
    od_hi = max(od0, min(0.100, 2.50 * od0))
    if od_hi <= od_lo:
        od_hi = od_lo + 1e-4
    bounds["structure.spar_od_m"] = (od_lo, od_hi)

    t0 = spec.structure.spar_thickness_m
    od_fixed = spec.structure.spar_od_m if "structure.spar_od_m" not in active_set else None
    max_t = (0.449 * od_fixed) if od_fixed is not None else min(0.015, 0.449 * od_hi)
    t_lo = min(t0, max(0.0003, 0.40 * t0))
    t_hi = max(t0, min(0.015, max_t))
    if t_hi <= t_lo:
        t_lo = min(t0, max_t)
        t_hi = max(t0, max_t)
        if t_hi <= t_lo:
            t_hi = t_lo + 1e-5
    bounds["structure.spar_thickness_m"] = (t_lo, t_hi)

    return {k: bounds[k] for k in active_levers}


def _project_lever_values(
    base_spec: AircraftSpec,
    raw_values: dict[str, float],
) -> dict[str, float]:
    """Enforce coupled geometric & structural domain invariants before spec construction."""
    projected = dict(raw_values)

    if "wing.span_m" in projected:
        y_boom_floor = (
            (2.0 * base_spec.structure.y_boom_m + 1e-4)
            if base_spec.structure.y_boom_m is not None
            else 0.0
        )
        span_floor = max(
            0.5,
            base_spec.wing.eff_mask_m + 1e-4,
            2.0 * base_spec.wing.y_batt_m + 1e-4,
            y_boom_floor,
        )
        projected["wing.span_m"] = max(projected["wing.span_m"], span_floor)

    has_od = "structure.spar_od_m" in projected
    has_t = "structure.spar_thickness_m" in projected
    if has_od and has_t:
        od = max(projected["structure.spar_od_m"], 1e-3)
        t = min(max(projected["structure.spar_thickness_m"], 1e-4), 0.449 * od)
        projected["structure.spar_od_m"] = od
        projected["structure.spar_thickness_m"] = t
    elif has_t:
        od_fixed = base_spec.structure.spar_od_m
        projected["structure.spar_thickness_m"] = min(
            max(projected["structure.spar_thickness_m"], 1e-4),
            0.449 * od_fixed,
        )
    elif has_od:
        t_fixed = base_spec.structure.spar_thickness_m
        projected["structure.spar_od_m"] = max(
            projected["structure.spar_od_m"],
            t_fixed / 0.449,
        )

    return projected


def _build_warm_start_points(
    u0: np.ndarray,
    active_levers: list[str],
    n_warm: int,
    rng: np.random.Generator,
) -> list[np.ndarray]:
    d = len(active_levers)
    points: list[np.ndarray] = [
        u0.copy(),
        np.full(d, 0.5, dtype=np.float64),
        np.full(d, 0.85, dtype=np.float64),
        np.asarray(
            [
                0.85
                if f in ("wing.span_m", "structure.spar_od_m", "structure.spar_thickness_m")
                else (0.25 if f == "wing.aspect_ratio" else 0.5)
                for f in active_levers
            ],
            dtype=np.float64,
        ),
    ]
    n_lhs = max(0, n_warm - len(points))
    if n_lhs > 0:
        # Stratified Latin-Hypercube grid with fixed seed for deterministic coverage
        lhs = np.empty((n_lhs, d), dtype=np.float64)
        for j in range(d):
            perm = rng.permutation(n_lhs)
            u_j = (perm + rng.random(n_lhs)) / float(n_lhs)
            lhs[:, j] = u_j
        for row in lhs:
            points.append(np.clip(row, 0.0, 1.0))
    return points[:n_warm]


def _compute_bottlenecks(
    *,
    spec: AircraftSpec,
    bundle: SolveBundle,
    caliber: Literal["limit", "bom"],
    active_levers: list[str],
    locked_set: set[str],
    auto_locked_measured: set[str],
    bounds: dict[str, tuple[float, float]],
    t_deadline: float,
) -> list[BottleneckAttribution]:
    failing = [
        (
            _check_normalized_violation(chk, bundle.propulsion.voltage_collapse),
            chk,
        )
        for chk in bundle.redlines.hard_checks
        if not chk.passed
    ]
    failing.sort(key=lambda item: (-item[0], item[1].symbol))
    if not failing:
        return []

    if not active_levers:
        out_locked: list[BottleneckAttribution] = []
        locked_sorted = sorted(locked_set)
        for sev, chk in failing[:3]:
            measured_note = (
                f" (measured-locked: {', '.join(sorted(auto_locked_measured))})"
                if auto_locked_measured
                else ""
            )
            hint = _HARDWARE_UNLOCK_HINTS.get(chk.symbol, "locked levers or fixed mission limits")
            out_locked.append(
                BottleneckAttribution(
                    redline_a=chk.symbol,
                    redline_b=None,
                    severity=round(_safe_float(max(0.0, sev)), 6),
                    conflicting_levers=locked_sorted,
                    unlock_guidance=(
                        f"0 free Auto-Trim levers available; unlock [{', '.join(locked_sorted)}] "
                        f"or adjust {hint}.{measured_note}"
                    ),
                )
            )
        return out_locked

    # Finite-difference margin sensitivities for active levers to detect trade-off conflicts
    margin_base: dict[str, float] = {}
    for chk in bundle.redlines.hard_checks:
        if chk.status == "N/A":
            continue
        sc = _check_scale(chk)
        margin_base[chk.symbol] = (chk.margin if math.isfinite(chk.margin) else -sc * 10.0) / sc

    # sens[symbol][lever] = d(norm_margin) / d(u_lever)
    sens: dict[str, dict[str, float]] = {sym: {} for sym in margin_base}
    for f in active_levers:
        if time.monotonic() >= t_deadline:
            break
        lo_j, hi_j = bounds[f]
        span_j = max(hi_j - lo_j, 1e-9)
        x_cur = _get_lever(spec, f)
        du = 0.02
        x_try = x_cur + du * span_j
        if x_try > hi_j:
            x_try = x_cur - du * span_j
            step = -du
        else:
            step = du
        if abs(x_try - x_cur) <= 1e-12:
            continue
        try:
            proj = _project_lever_values(spec, {f: x_try})
            cand = _build_candidate_spec(spec, proj)
            b_pert = _solve_single_core(cand, mode=None, caliber=caliber)
        except (PhysicsValidationError, PhysicsDomainError, ValueError):
            continue
        for chk in b_pert.redlines.hard_checks:
            if chk.symbol not in margin_base:
                continue
            sc = _check_scale(chk)
            m_pert = (chk.margin if math.isfinite(chk.margin) else -sc * 10.0) / sc
            sens[chk.symbol][f] = (m_pert - margin_base[chk.symbol]) / step

    tight_checks = sorted(
        [
            (margin_base[chk.symbol], chk)
            for chk in bundle.redlines.hard_checks
            if chk.status != "N/A" and chk.symbol in margin_base and (not chk.passed or margin_base[chk.symbol] < 0.25)
        ],
        key=lambda item: (item[0], item[1].symbol),
    )

    pair_candidates: list[tuple[float, str, str | None, list[str], str]] = []
    seen_pairs: set[tuple[str, str | None]] = set()

    for sev_a, chk_a in failing:
        sym_a = chk_a.symbol
        best_pair: tuple[float, str, list[str]] | None = None
        for _m_b, chk_b in tight_checks:
            sym_b = chk_b.symbol
            if sym_b == sym_a:
                continue
            conflicts: list[str] = []
            for f in active_levers:
                sa = sens.get(sym_a, {}).get(f, 0.0)
                sb = sens.get(sym_b, {}).get(f, 0.0)
                if sa * sb < -1e-6:
                    conflicts.append(f)
            if conflicts:
                sev_b = _check_normalized_violation(chk_b, bundle.propulsion.voltage_collapse)
                comb_sev = sev_a + sev_b + 0.05 * len(conflicts)
                if best_pair is None or comb_sev > best_pair[0]:
                    best_pair = (comb_sev, sym_b, sorted(conflicts))

        if best_pair is not None:
            comb_sev, sym_b, conflicts = best_pair
            pair_key = (sym_a, sym_b)
            rev_key = (sym_b, sym_a)
            if pair_key not in seen_pairs and rev_key not in seen_pairs:
                seen_pairs.add(pair_key)
                hint_a = _HARDWARE_UNLOCK_HINTS.get(sym_a, "mission/hardware parameters")
                locked_note = (
                    f" Locked levers ({', '.join(sorted(locked_set))}) further constrain recovery."
                    if locked_set
                    else ""
                )
                pair_candidates.append(
                    (
                        comb_sev,
                        sym_a,
                        sym_b,
                        conflicts,
                        (
                            f"Conflict between {sym_a} and {sym_b} across [{', '.join(conflicts)}]; "
                            f"relax or adjust {hint_a}.{locked_note}"
                        ),
                    )
                )
                continue

        # Fallback: single binding redline without active-lever conflict pair
        hint_a = _HARDWARE_UNLOCK_HINTS.get(sym_a, "fixed mission/hardware constraints")
        relevant = [
            f for f in active_levers if sym_a in _LEVER_REDLINE_HINTS.get(f, ())
        ]
        if not relevant:
            relevant = sorted(locked_set) if locked_set else list(active_levers[:2])
        pair_candidates.append(
            (
                sev_a,
                sym_a,
                None,
                sorted(relevant),
                f"{sym_a} cannot be satisfied within whitelist lever bounds; adjust {hint_a}.",
            )
        )

    pair_candidates.sort(key=lambda it: (-it[0], it[1], it[2] or ""))
    return [
        BottleneckAttribution(
            redline_a=sym_a,
            redline_b=sym_b,
            severity=round(_safe_float(max(0.0, sev)), 6),
            conflicting_levers=levers,
            unlock_guidance=guidance,
        )
        for sev, sym_a, sym_b, levers, guidance in pair_candidates[:3]
    ]


def auto_trim(request: AutoTrimRequest) -> AutoTrimResult:
    """Optimize whitelisted geometry/structural levers to satisfy all hard redlines."""
    t_start = time.monotonic()
    t_deadline = t_start + float(request.timeout_s)

    input_spec = request.spec.model_copy(deep=True)
    caliber = request.caliber

    eligible_levers = [
        f
        for f in AUTOTRIM_LEVER_WHITELIST
        if not (f == "tail.volume_h" and input_spec.tail.tail_type == "tailless")
    ]
    auto_locked_measured = {
        f
        for f in eligible_levers
        if input_spec.provenance.get(f) == "measured" and not request.allow_override_measured
    }
    locked_set = set(request.locked_vars) | auto_locked_measured
    active_levers = [f for f in eligible_levers if f not in locked_set]

    # Eval 1: full baseline solve_single (with Taint Tracking %)
    before_bundle = solve_single(input_spec, mode=None, caliber=caliber)
    evals_used = 1

    if before_bundle.redlines.hard_passed:
        clean_bundle = _sanitize_bundle(before_bundle)
        return AutoTrimResult(
            status="exact",
            reason_code="already_feasible",
            spec=input_spec.model_copy(deep=True),
            auto_sized_fields=[],
            diffs=[],
            before_bundle=clean_bundle,
            after_bundle=clean_bundle.model_copy(deep=True),
            bottlenecks=[],
            evals_used=evals_used,
            elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
            message="Baseline specification already satisfies all hard redlines.",
        )

    if request.max_evals <= 1 or request.timeout_s <= 1e-6:
        clean_bundle = _sanitize_bundle(before_bundle)
        return AutoTrimResult(
            status="solver_diverged",
            reason_code="diverged",
            spec=input_spec.model_copy(deep=True),
            auto_sized_fields=[],
            diffs=[],
            before_bundle=clean_bundle,
            after_bundle=clean_bundle.model_copy(deep=True),
            bottlenecks=[],
            evals_used=evals_used,
            elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
            message="Optimization budget or timeout precluded any search step.",
        )

    if not active_levers:
        clean_bundle = _sanitize_bundle(before_bundle)
        bottlenecks = _compute_bottlenecks(
            spec=input_spec,
            bundle=clean_bundle,
            caliber=caliber,
            active_levers=[],
            locked_set=locked_set,
            auto_locked_measured=auto_locked_measured,
            bounds={},
            t_deadline=t_deadline,
        )
        return AutoTrimResult(
            status="approximate",
            reason_code="infeasible",
            spec=input_spec.model_copy(deep=True),
            auto_sized_fields=[],
            diffs=[],
            before_bundle=clean_bundle,
            after_bundle=clean_bundle.model_copy(deep=True),
            bottlenecks=bottlenecks,
            evals_used=evals_used,
            elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
            message="No free Auto-Trim levers available; baseline redlines remain unsatisfied.",
        )

    bounds = _compute_lever_bounds(input_spec, active_levers)
    d = len(active_levers)
    lo_vec = np.asarray([bounds[f][0] for f in active_levers], dtype=np.float64)
    hi_vec = np.asarray([bounds[f][1] for f in active_levers], dtype=np.float64)
    span_vec = np.maximum(hi_vec - lo_vec, 1e-12)
    x0_vec = np.asarray([_get_lever(input_spec, f) for f in active_levers], dtype=np.float64)
    u0 = np.clip((x0_vec - lo_vec) / span_vec, 0.0, 1.0)

    base_viol = _bundle_violation(before_bundle)
    best_u = u0.copy()
    best_spec = input_spec.model_copy(deep=True)
    best_viol = base_viol
    best_passed = False
    best_obj = 1e-3 + base_viol
    opt_evals = 0
    stopped_by_budget = False

    def _eval_u(u_in: np.ndarray) -> float:
        nonlocal evals_used, opt_evals, best_u, best_spec, best_viol, best_passed, best_obj, stopped_by_budget

        if evals_used >= request.max_evals or time.monotonic() >= t_deadline:
            stopped_by_budget = True
            raise _BudgetExhaustedError()

        u_clipped = np.clip(np.asarray(u_in, dtype=np.float64), 0.0, 1.0)
        if not np.all(np.isfinite(u_clipped)):
            evals_used += 1
            opt_evals += 1
            return 1.0e6

        x_raw = lo_vec + u_clipped * span_vec
        raw_map = {f: float(x_raw[j]) for j, f in enumerate(active_levers)}
        proj_map = _project_lever_values(input_spec, raw_map)

        try:
            cand_spec = _build_candidate_spec(input_spec, proj_map)
            core_bundle = _solve_single_core(cand_spec, mode=None, caliber=caliber)
        except (PhysicsValidationError, PhysicsDomainError, ValueError):
            evals_used += 1
            opt_evals += 1
            return 1.0e6

        evals_used += 1
        opt_evals += 1

        viol = _bundle_violation(core_bundle)
        passed = bool(core_bundle.redlines.hard_passed)
        x_proj_vec = np.asarray([proj_map[f] for f in active_levers], dtype=np.float64)
        pert = float(np.mean(((x_proj_vec - x0_vec) / span_vec) ** 2))
        obj = (1e-4 * pert) if passed else (1e-3 + viol)

        is_better = False
        if passed and not best_passed:
            is_better = True
        elif passed and best_passed:
            is_better = obj < best_obj - 1e-12
        elif not passed and not best_passed:
            is_better = viol < best_viol - 1e-9

        if is_better:
            best_u = np.clip((x_proj_vec - lo_vec) / span_vec, 0.0, 1.0)
            best_spec = cand_spec
            best_viol = viol
            best_passed = passed
            best_obj = obj

        return float(obj)

    # Check immediate timeout before starting warm-start loop
    if time.monotonic() >= t_deadline or evals_used >= request.max_evals:
        clean_bundle = _sanitize_bundle(before_bundle)
        return AutoTrimResult(
            status="solver_diverged",
            reason_code="diverged",
            spec=input_spec.model_copy(deep=True),
            auto_sized_fields=[],
            diffs=[],
            before_bundle=clean_bundle,
            after_bundle=clean_bundle.model_copy(deep=True),
            bottlenecks=[],
            evals_used=evals_used,
            elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
            message="Timeout expired before optimization could evaluate any candidate.",
        )

    rng = np.random.default_rng(20261227)
    feasible_at_eval: int | None = None

    def _eval_u_tracked(u_in: np.ndarray) -> float:
        nonlocal feasible_at_eval
        val = _eval_u(u_in)
        if best_passed and feasible_at_eval is None:
            feasible_at_eval = opt_evals
        if feasible_at_eval is not None and (opt_evals - feasible_at_eval) >= 12:
            raise _BudgetExhaustedError()
        return val

    # Stage 1: Coupled-gradient L-BFGS-B from baseline u0 (preserves minimal perturbation)
    # Note: before_bundle already evaluated u0 (evals_used == 1), so do not duplicate u0 here.
    if (
        not best_passed
        and not stopped_by_budget
        and evals_used < request.max_evals
        and time.monotonic() < t_deadline
    ):
        rem_evals = request.max_evals - evals_used
        if rem_evals >= d + 2:
            stage1_cap = min(rem_evals, max(32, int(0.32 * request.max_evals)))
            with contextlib.suppress(_BudgetExhaustedError):
                minimize(
                    _eval_u_tracked,
                    u0.copy(),
                    method="L-BFGS-B",
                    bounds=[(0.0, 1.0)] * d,
                    options={"maxiter": 18, "maxfun": stage1_cap, "eps": 1e-2, "ftol": 1e-6},
                )

    # Stage 2A: Deterministic multi-start warm-start grid whenever baseline remains infeasible
    # (runs even if L-BFGS-B converged at an infeasible local minimum or rem_evals < d + 2)
    viol_before_warm = best_viol
    if (
        not best_passed
        and not stopped_by_budget
        and evals_used < request.max_evals
        and time.monotonic() < t_deadline
    ):
        rem_evals = request.max_evals - evals_used
        n_warm = min(max(6, request.max_evals // 40), max(2, rem_evals // 3 + 1))
        warm_points = _build_warm_start_points(u0, active_levers, n_warm, rng)
        try:
            for u_pt in warm_points[1:]:
                _eval_u_tracked(u_pt)
                if best_passed:
                    break
        except _BudgetExhaustedError:
            pass

    # Optional short L-BFGS-B polish if warm-start uncovered a strictly better basin
    if (
        not best_passed
        and best_viol < viol_before_warm - 1e-9
        and not stopped_by_budget
        and evals_used < request.max_evals
        and time.monotonic() < t_deadline
    ):
        rem_evals = request.max_evals - evals_used
        if rem_evals >= d + 2:
            polish_cap = min(rem_evals, max(24, int(0.16 * request.max_evals)))
            with contextlib.suppress(_BudgetExhaustedError):
                minimize(
                    _eval_u_tracked,
                    best_u.copy(),
                    method="L-BFGS-B",
                    bounds=[(0.0, 1.0)] * d,
                    options={"maxiter": 12, "maxfun": polish_cap, "eps": 1e-2, "ftol": 1e-6},
                )

    # Stage 2B: Powell fallback whenever still infeasible and budget/time remain
    if (
        not best_passed
        and not stopped_by_budget
        and evals_used < request.max_evals
        and time.monotonic() < t_deadline
    ):
        rem_evals = request.max_evals - evals_used
        powell_cap = min(rem_evals, max(24, int(0.28 * request.max_evals)))
        if powell_cap >= d + 2:
            with contextlib.suppress(_BudgetExhaustedError):
                minimize(
                    _eval_u_tracked,
                    best_u.copy(),
                    method="Powell",
                    bounds=[(0.0, 1.0)] * d,
                    options={"maxfev": powell_cap, "xtol": 1.5e-2, "ftol": 1e-4},
                )
        else:
            stopped_by_budget = True

    if opt_evals == 0:
        clean_bundle = _sanitize_bundle(before_bundle)
        return AutoTrimResult(
            status="solver_diverged",
            reason_code="diverged",
            spec=input_spec.model_copy(deep=True),
            auto_sized_fields=[],
            diffs=[],
            before_bundle=clean_bundle,
            after_bundle=clean_bundle.model_copy(deep=True),
            bottlenecks=[],
            evals_used=evals_used,
            elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
            message="Optimization executed zero evaluations within budget/timeout.",
        )

    if not best_passed and (evals_used >= request.max_evals or time.monotonic() >= t_deadline):
        stopped_by_budget = True

    # Finalize spec, provenance, diffs, and single full after_bundle evaluation
    improved = best_passed or (best_viol < base_viol - 1e-9)
    final_spec = input_spec.model_copy(deep=True)
    auto_sized_fields: list[str] = []
    diffs: list[SpecFieldDiff] = []

    if improved:
        changed_updates: dict[str, float] = {}
        new_prov = dict(final_spec.provenance)
        for field in active_levers:
            before_val = _get_lever(input_spec, field)
            after_val = _get_lever(best_spec, field)
            if abs(after_val - before_val) > 1e-12:
                changed_updates[field] = after_val
                new_prov[field] = "auto-sized"
                auto_sized_fields.append(field)
                delta_pct = (
                    0.0
                    if abs(before_val) <= 1e-12
                    else 100.0 * (after_val - before_val) / abs(before_val)
                )
                diffs.append(
                    SpecFieldDiff(
                        field=field,
                        before=_safe_float(before_val),
                        after=_safe_float(after_val),
                        unit=AUTOTRIM_LEVER_UNITS[field],
                        delta_pct=_safe_float(delta_pct),
                        overrode_measured=(input_spec.provenance.get(field) == "measured"),
                    )
                )
        if changed_updates:
            final_spec = _build_candidate_spec(final_spec, changed_updates).model_copy(
                update={"provenance": new_prov}
            )
            after_bundle = solve_single(final_spec, mode=None, caliber=caliber)
        else:
            after_bundle = before_bundle.model_copy(deep=True)
    else:
        after_bundle = before_bundle.model_copy(deep=True)

    clean_before = _sanitize_bundle(before_bundle)
    clean_after = _sanitize_bundle(after_bundle)

    if clean_after.redlines.hard_passed:
        return AutoTrimResult(
            status="exact",
            reason_code="converged",
            spec=final_spec,
            auto_sized_fields=auto_sized_fields,
            diffs=diffs,
            before_bundle=clean_before,
            after_bundle=clean_after,
            bottlenecks=[],
            evals_used=evals_used,
            elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
            message=(
                f"Converged to feasible trim in {evals_used} evaluations "
                f"(modified {len(auto_sized_fields)} lever(s))."
            ),
        )

    bottleneck_deadline = max(t_deadline, time.monotonic() + 0.5)
    bottlenecks = _compute_bottlenecks(
        spec=final_spec,
        bundle=clean_after,
        caliber=caliber,
        active_levers=active_levers,
        locked_set=locked_set,
        auto_locked_measured=auto_locked_measured,
        bounds=bounds,
        t_deadline=bottleneck_deadline,
    )
    reason_code: Literal["infeasible", "budget_exhausted"] = (
        "budget_exhausted" if stopped_by_budget else "infeasible"
    )
    msg = (
        f"Auto-Trim reached evaluation/time budget ({evals_used} evals); "
        f"best candidate remains unfeasible."
        if reason_code == "budget_exhausted"
        else f"Specification infeasible within whitelisted 6-lever bounds ({evals_used} evals)."
    )
    return AutoTrimResult(
        status="approximate",
        reason_code=reason_code,
        spec=final_spec,
        auto_sized_fields=auto_sized_fields,
        diffs=diffs,
        before_bundle=clean_before,
        after_bundle=clean_after,
        bottlenecks=bottlenecks,
        evals_used=evals_used,
        elapsed_s=_safe_float(max(0.0, time.monotonic() - t_start)),
        message=msg,
    )
