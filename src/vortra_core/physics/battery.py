"""Battery DCIR quadratic solver and vectorized Traub (2011) Eq. 21-25 stepping."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from vortra_core.exceptions import PhysicsDomainError
from vortra_core.physics.atmosphere import (
    is_scalar_value,
    maybe_scalar,
    require_positive,
)
from vortra_core.rag.registry import check_equation_bounds


def solve_dcir_current(
    v_ocv: float | np.ndarray,
    r_dcir_ohm: float | np.ndarray,
    p_req_w: float | np.ndarray,
    raise_on_collapse: bool = True,
) -> tuple[float | np.ndarray, bool | np.ndarray]:
    """Solve V_ocv * I - R_dcir * I^2 = P_req for the physical lower-current root.

    In scalar mode (raise_on_collapse=True), raises PhysicsDomainError on V_ocv^2 < 4*R*P.
    In batch mode (raise_on_collapse=False), returns NaN and collapsed=True for collapsed elements.
    """
    scalar = is_scalar_value(v_ocv) and is_scalar_value(r_dcir_ohm) and is_scalar_value(p_req_w)
    v = require_positive(v_ocv, "v_ocv")
    r = require_positive(r_dcir_ohm, "r_dcir_ohm")
    p = require_positive(p_req_w, "p_req_w")

    v_b, r_b, p_b = np.broadcast_arrays(v, r, p)
    disc = v_b**2 - 4.0 * r_b * p_b
    collapsed = disc < 0.0

    if bool(np.any(collapsed)) and raise_on_collapse:
        raise PhysicsDomainError(
            "Voltage collapse: V_ocv^2 < 4 * R_DCIR * P_req (no real current solution)"
        )

    safe_disc = np.where(collapsed, 0.0, disc)
    i_arr = (v_b - np.sqrt(safe_disc)) / (2.0 * r_b)
    i_arr = np.where(collapsed, np.nan, i_arr)

    if scalar:
        return float(i_arr), bool(collapsed)
    return i_arr, collapsed


def traub_closed_form_endurance_min(
    capacity_ah: float | np.ndarray,
    current_a: float | np.ndarray,
    peukert_n: float | np.ndarray,
    peukert_rt_h: float | np.ndarray,
    dod: float | np.ndarray,
) -> float | np.ndarray:
    """Closed-form Traub (2011) Eq. 5b with linear DoD factor (matches L0)."""
    scalar = (
        is_scalar_value(capacity_ah)
        and is_scalar_value(current_a)
        and is_scalar_value(peukert_n)
        and is_scalar_value(peukert_rt_h)
        and is_scalar_value(dod)
    )
    cap = require_positive(capacity_ah, "capacity_ah")
    cur = require_positive(current_a, "current_a")
    pn = require_positive(peukert_n, "peukert_n")
    rt = require_positive(peukert_rt_h, "peukert_rt_h")
    d = require_positive(dod, "dod")

    t_min = d * (rt / np.power(cur, pn)) * np.power(cap / rt, pn) * 60.0
    return maybe_scalar(t_min, scalar)


def traub_coupled_stepping(
    v0_v: float | np.ndarray,
    k1_v_per_ah: float | np.ndarray,
    v_cutoff_v: float | np.ndarray,
    r_dcir_ohm: float | np.ndarray,
    p_req_w: float | np.ndarray,
    capacity_ah: float | np.ndarray,
    peukert_n: float | np.ndarray,
    peukert_rt_h: float | np.ndarray,
    dod: float | np.ndarray,
    dt_s: float = 1.0,
    raise_on_collapse: bool = True,
    allow_all_collapse: bool = False,
) -> dict[str, Any]:
    """Vectorized Traub (2011) Eq. 21-25 coupled voltage-current Peukert time-stepping.

    Works identically for scalar floats and 1D (N,) float64 arrays (< 1e-12 parity).
    """
    inputs = [v0_v, k1_v_per_ah, v_cutoff_v, r_dcir_ohm, p_req_w, capacity_ah, peukert_n, peukert_rt_h, dod]
    scalar = all(is_scalar_value(x) for x in inputs)

    dt_pos = float(require_positive(dt_s, "dt_s"))
    dt_h = dt_pos / 3600.0

    v0 = require_positive(v0_v, "V_0_v")
    k1 = np.asarray(k1_v_per_ah, dtype=np.float64)
    if bool(np.any(k1 < 0.0)) or not bool(np.all(np.isfinite(k1))):
        raise PhysicsDomainError("k_1_v_per_ah must be finite and >= 0")
    vcut = require_positive(v_cutoff_v, "V_cutoff_v")
    r_dcir = require_positive(r_dcir_ohm, "r_dcir_ohm")
    p_req = require_positive(p_req_w, "p_req_w")
    c_rated = require_positive(capacity_ah, "capacity_ah")
    n_peuk = require_positive(peukert_n, "peukert_n")
    rt_h = require_positive(peukert_rt_h, "peukert_rt_h")
    dod_arr = require_positive(dod, "dod")

    v0_b, k1_b, vcut_b, r_b, p_b, c_b, n_b, rt_b, dod_b = np.broadcast_arrays(
        v0, k1, vcut, r_dcir, p_req, c_rated, n_peuk, rt_h, dod_arr
    )
    shape = v0_b.shape
    v0_f = v0_b.reshape(-1).copy()
    k1_f = k1_b.reshape(-1).copy()
    vcut_f = vcut_b.reshape(-1).copy()
    r_f = r_b.reshape(-1).copy()
    p_f = p_b.reshape(-1).copy()
    c_f = c_b.reshape(-1).copy()
    n_f = n_b.reshape(-1).copy()
    rt_f = rt_b.reshape(-1).copy()
    dod_f = dod_b.reshape(-1).copy()

    max_steps = int(np.ceil(86400.0 / dt_pos))

    # Pure-Python IEEE-754 float64 fast-path for single-element evaluations
    # (eliminates per-step NumPy dispatch overhead while keeping batch path identical).
    if v0_f.size == 1:
        v0_s = float(v0_f[0])
        k1_s = float(k1_f[0])
        vcut_s = float(vcut_f[0])
        r_s = float(r_f[0])
        p_s = float(p_f[0])
        c_s = float(c_f[0])
        n_s = float(n_f[0])
        rt_s = float(rt_f[0])
        dod_s = float(dod_f[0])

        disc0 = v0_s * v0_s - 4.0 * r_s * p_s
        if disc0 < 0.0:
            if raise_on_collapse:
                raise PhysicsDomainError(
                    "Voltage collapse: V_ocv^2 < 4 * R_DCIR * P_req (no real current solution)"
                )
            if not allow_all_collapse:
                raise PhysicsDomainError("100% of samples suffered initial voltage collapse")
            i0_s = math.nan
            t_end_s_val = math.nan
            collapsed_s = True
        else:
            i0_s = (v0_s - math.sqrt(disc0)) / (2.0 * r_s)
            collapsed_s = False
            one_minus_n = 1.0 - n_s
            rt_pow_s = rt_s**one_minus_n
            c_pow_s = c_s**n_s
            c0_s = (
                math.inf
                if (i0_s <= 0.0 and one_minus_n < 0.0)
                else (i0_s**one_minus_n) * rt_pow_s * c_pow_s
            )
            c_rem_target_s = (1.0 - dod_s) * c0_s
            c_j_s = c0_s
            sum_ah_s = 0.0
            v_term_prev_s = v0_s - i0_s * r_s
            t_end_s_val = math.nan

            if v_term_prev_s <= vcut_s or c_j_s <= c_rem_target_s:
                t_end_s_val = 0.0
            else:
                two_r = 2.0 * r_s
                for step in range(max_steps):
                    v_ocv = v0_s - k1_s * (c0_s - c_j_s)
                    disc = v_ocv * v_ocv - 4.0 * r_s * p_s
                    if disc < 0.0 or v_ocv <= 0.0:
                        if raise_on_collapse:
                            raise PhysicsDomainError(
                                "Voltage collapse during Traub discharge stepping (V_ocv^2 < 4 * R * P)"
                            )
                        collapsed_s = True
                        t_end_s_val = math.nan
                        break

                    i_next = (v_ocv - math.sqrt(disc)) / two_r
                    v_term = v_ocv - i_next * r_s
                    sum_ah_s += i_next * dt_h
                    c_next = (
                        math.inf
                        if (i_next <= 0.0 and one_minus_n < 0.0)
                        else (i_next**one_minus_n) * rt_pow_s * c_pow_s - sum_ah_s
                    )

                    if c_next <= c_rem_target_s:
                        denom_dod = c_j_s - c_next
                        frac = (
                            min(1.0, max(0.0, (c_j_s - c_rem_target_s) / denom_dod))
                            if abs(denom_dod) > 1e-15
                            else 1.0
                        )
                        t_end_s_val = (step + frac) * dt_pos
                        break

                    if v_term <= vcut_s:
                        denom_v = v_term_prev_s - v_term
                        frac = (
                            min(1.0, max(0.0, (v_term_prev_s - vcut_s) / denom_v))
                            if abs(denom_v) > 1e-15
                            else 1.0
                        )
                        t_end_s_val = (step + frac) * dt_pos
                        break

                    c_j_s = c_next
                    v_term_prev_s = v_term

            if collapsed_s and (raise_on_collapse or not allow_all_collapse):
                raise PhysicsDomainError("100% of samples collapsed during Traub time-stepping")

        warnings = check_equation_bounds(
            "L1_BATT_TRAUB_STEPPING",
            {"peukert_n": n_peuk, "dod": dod_arr},
            subsystem="propulsion",
        )
        t_min_s = t_end_s_val / 60.0
        if scalar:
            return {
                "t_real_min": float(t_min_s),
                "i_initial_a": float(i0_s),
                "voltage_collapse": bool(collapsed_s),
                "warnings": warnings,
            }
        return {
            "t_real_min": np.array([t_min_s], dtype=np.float64).reshape(shape),
            "i_initial_a": np.array([i0_s], dtype=np.float64).reshape(shape),
            "voltage_collapse": np.array([collapsed_s], dtype=bool).reshape(shape),
            "warnings": warnings,
        }

    # Eq. 21 + DCIR quadratic at t=0
    i0, coll0 = solve_dcir_current(v0_f, r_f, p_f, raise_on_collapse=raise_on_collapse)
    i0_arr = np.asarray(i0, dtype=np.float64)
    collapsed = np.asarray(coll0, dtype=bool).copy()

    if bool(np.all(collapsed)) and (raise_on_collapse or not allow_all_collapse):
        raise PhysicsDomainError("100% of samples suffered initial voltage collapse")

    # Eq. 22: initial Peukert effective capacity C_0 (Ah)
    safe_i0 = np.where(collapsed, 1.0, i0_arr)
    c0 = np.power(safe_i0, 1.0 - n_f) * np.power(rt_f, 1.0 - n_f) * np.power(c_f, n_f)
    c_rem_target = (1.0 - dod_f) * c0

    c_j = c0.copy()
    sum_ah = np.zeros_like(c0)
    t_end_s = np.full_like(c0, np.nan)
    v_term_prev = v0_f - safe_i0 * r_f

    active = (~collapsed) & (v_term_prev > vcut_f) & (c_j > c_rem_target)
    t_end_s = np.where((~collapsed) & (~active), 0.0, t_end_s)

    # Cap max steps generously (e.g., 24 hours = 86400 s / dt_s)
    rt_pow = np.power(rt_f, 1.0 - n_f)
    c_pow = np.power(c_f, n_f)

    for step in range(max_steps):
        if not bool(np.any(active)):
            break

        # Eq. 23: V_ocv,j+1 = V0 - k1 * (C0 - C_j)
        v_ocv = v0_f - k1_f * (c0 - c_j)

        # Eq. 24 + DCIR: quadratic solve for i_{j+1}
        disc = v_ocv**2 - 4.0 * r_f * p_f
        step_collapse = active & ((disc < 0.0) | (v_ocv <= 0.0))
        if bool(np.any(step_collapse)):
            if raise_on_collapse:
                raise PhysicsDomainError(
                    "Voltage collapse during Traub discharge stepping (V_ocv^2 < 4 * R * P)"
                )
            collapsed |= step_collapse
            active &= ~step_collapse
            t_end_s = np.where(step_collapse, np.nan, t_end_s)
            if not bool(np.any(active)):
                break

        safe_disc = np.where(active, np.maximum(disc, 0.0), 0.0)
        i_next = np.where(active, (v_ocv - np.sqrt(safe_disc)) / (2.0 * r_f), 1.0)
        v_term = np.where(active, v_ocv - i_next * r_f, v_term_prev)

        sum_ah = np.where(active, sum_ah + i_next * dt_h, sum_ah)
        c_next = np.where(active, np.power(i_next, 1.0 - n_f) * rt_pow * c_pow - sum_ah, c_j)

        hit_dod = active & (c_next <= c_rem_target)
        hit_vcut = active & (~hit_dod) & (v_term <= vcut_f)
        finished = hit_dod | hit_vcut

        if bool(np.any(finished)):
            frac = np.ones_like(c0)
            denom_dod = c_j - c_next
            frac_dod = np.where(
                hit_dod & (np.abs(denom_dod) > 1e-15),
                np.clip((c_j - c_rem_target) / np.where(np.abs(denom_dod) > 1e-15, denom_dod, 1.0), 0.0, 1.0),
                1.0,
            )
            denom_v = v_term_prev - v_term
            frac_v = np.where(
                hit_vcut & (np.abs(denom_v) > 1e-15),
                np.clip((v_term_prev - vcut_f) / np.where(np.abs(denom_v) > 1e-15, denom_v, 1.0), 0.0, 1.0),
                1.0,
            )
            frac = np.where(hit_dod, frac_dod, np.where(hit_vcut, frac_v, 1.0))
            t_end_s = np.where(finished, (step + frac) * dt_pos, t_end_s)
            active &= ~finished

        c_j = np.where(active, c_next, c_j)
        v_term_prev = np.where(active, v_term, v_term_prev)

    if bool(np.all(collapsed)) and (raise_on_collapse or not allow_all_collapse):
        raise PhysicsDomainError("100% of samples collapsed during Traub time-stepping")

    t_min_arr = (t_end_s / 60.0).reshape(shape)
    coll_arr = collapsed.reshape(shape)
    i0_out = i0_arr.reshape(shape)

    warnings = check_equation_bounds(
        "L1_BATT_TRAUB_STEPPING",
        {"peukert_n": n_peuk, "dod": dod_arr},
        subsystem="propulsion",
    )

    return {
        "t_real_min": float(t_min_arr) if scalar else t_min_arr,
        "i_initial_a": float(i0_out) if scalar else i0_out,
        "voltage_collapse": bool(coll_arr) if scalar else coll_arr,
        "warnings": warnings,
    }
