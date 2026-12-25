"""Structures module: spar/boom Tsai-Hill, Garbowski/Mrowczynski cardboard, and bolted joints."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

import numpy as np
from scipy.interpolate import PchipInterpolator

from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.atmosphere import (
    G0_MS2,
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)
from vortra_core.physics.geometry import compute_tube_section
from vortra_core.rag.registry import check_equation_bounds, load_mrowczynski_2024
from vortra_core.schema.aircraft import (
    AircraftSpec,
    BoomLayout,
    FidelityLevel,
    FluteType,
    SkinMode,
    TailType,
)


@lru_cache(maxsize=48)
def _get_mrowczynski_row_pchip(flute: str, prop: str) -> tuple[np.ndarray, list[PchipInterpolator]]:
    data = load_mrowczynski_2024()
    if flute not in data["flutes"]:
        raise PhysicsValidationError(f"Unsupported corrugated flute '{flute}'")
    flute_data = data["flutes"][flute]
    if prop not in flute_data["matrices"]:
        raise PhysicsValidationError(f"Unsupported Mrowczynski property '{prop}'")
    t_grid = np.asarray(data["temperatures_c"], dtype=np.float64)
    rh_grid = np.asarray(data["relative_humidities_pct"], dtype=np.float64)
    mat = np.asarray(flute_data["matrices"][prop], dtype=np.float64)
    row_interps = [PchipInterpolator(rh_grid, mat[i, :], extrapolate=True) for i in range(len(t_grid))]
    return t_grid, row_interps


def mrowczynski_knockdown(
    flute: FluteType | str,
    prop: str,
    temperature_c: float | np.ndarray,
    relative_humidity_pct: float | np.ndarray,
) -> dict[str, Any]:
    """Evaluate 2D shape-preserving PCHIP knockdown over Mrowczynski (2024) 6x7 matrices.

    Supports scalar floats and 1D (N,) float64 arrays. Emits EXTRAPOLATION_WARN when
    temperature_c not in [10, 60] C or relative_humidity_pct not in [30, 90]%.
    """
    scalar = is_scalar_value(temperature_c) and is_scalar_value(relative_humidity_pct)
    t_arr = as_float64(temperature_c, "temperature_c")
    rh_arr = as_float64(relative_humidity_pct, "relative_humidity_pct")
    if bool(np.any((rh_arr < 0.0) | (rh_arr > 100.0))):
        raise PhysicsValidationError("relative_humidity_pct must be in [0, 100]%")

    t_b, rh_b = np.broadcast_arrays(t_arr, rh_arr)
    t_grid, row_interps = _get_mrowczynski_row_pchip(str(flute), str(prop))

    # Evaluate PCHIP along RH for each of the 6 temperature rows, then PCHIP along T
    # Shape: (6, M) where M = t_b.size
    rh_flat = rh_b.reshape(-1)
    t_flat = t_b.reshape(-1)
    row_vals = np.vstack([interp(rh_flat) for interp in row_interps])

    # Vectorized 1D PCHIP evaluation along T for each sample column
    # Note: for N samples, building per-column PchipInterpolator is fast for small N,
    # or exact vectorized PCHIP cubic Hermite evaluation across the 6 temperature knots!
    if t_flat.size == 1:
        col_interp = PchipInterpolator(t_grid, row_vals[:, 0], extrapolate=True)
        out = np.asarray([float(col_interp(t_flat[0]))], dtype=np.float64)
    else:
        # Compute PCHIP derivatives along axis 0 (the 6 temperature knots) in pure NumPy
        h_k = np.diff(t_grid)[:, None]  # (5, M)
        delta_k = np.diff(row_vals, axis=0) / h_k  # (5, M)
        d = np.zeros_like(row_vals)
        # Interior points (k = 1..4): weighted harmonic mean if same sign
        for k in range(1, len(t_grid) - 1):
            same = (delta_k[k - 1] * delta_k[k]) > 0.0
            w1 = 2.0 * h_k[k] + h_k[k - 1]
            w2 = h_k[k] + 2.0 * h_k[k - 1]
            safe_d0 = np.where(same, delta_k[k - 1], 1.0)
            safe_d1 = np.where(same, delta_k[k], 1.0)
            d[k] = np.where(same, (w1 + w2) / (w1 / safe_d0 + w2 / safe_d1), 0.0)
        # Endpoints (SciPy PCHIP one-sided three-point formula)
        for idx, _adj, s0, s1 in [(0, 1, 0, 1), (-1, -2, -1, -2)]:
            h0 = h_k[s0]
            h1 = h_k[s1]
            d_end = ((2.0 * h0 + h1) * delta_k[s0] - h0 * delta_k[s1]) / (h0 + h1)
            d_end = np.where(d_end * delta_k[s0] <= 0.0, 0.0, d_end)
            mask_cap = (delta_k[s0] * delta_k[s1] <= 0.0) & (np.abs(d_end) > 3.0 * np.abs(delta_k[s0]))
            d_end = np.where(mask_cap, 3.0 * delta_k[s0], d_end)
            d[idx] = d_end

        # Evaluate piecewise cubic Hermite at t_flat
        seg = np.clip(np.searchsorted(t_grid, t_flat, side="right") - 1, 0, len(t_grid) - 2)
        cols = np.arange(t_flat.size)
        dt = t_flat - t_grid[seg]
        h_seg = h_k[seg, 0]
        s = dt / h_seg
        h00 = 2.0 * s**3 - 3.0 * s**2 + 1.0
        h10 = s**3 - 2.0 * s**2 + s
        h01 = -2.0 * s**3 + 3.0 * s**2
        h11 = s**3 - s**2
        out = (
            h00 * row_vals[seg, cols]
            + h10 * h_seg * d[seg, cols]
            + h01 * row_vals[seg + 1, cols]
            + h11 * h_seg * d[seg + 1, cols]
        )

    out_shaped = np.maximum(out.reshape(t_b.shape), 1e-4)
    warnings = check_equation_bounds(
        "L1_STRUCT_HUMIDITY_MROWCZYNSKI",
        {"temperature_c": t_b, "relative_humidity_pct": rh_b},
        subsystem="cardboard",
    )
    return {
        "factor": maybe_scalar(out_shaped, scalar),
        "warnings": warnings,
    }


def _seydel_knockdown(
    flute: FluteType | str,
    temperature_c: float | np.ndarray,
    relative_humidity_pct: float | np.ndarray,
) -> dict[str, Any]:
    """Seydel (1933) orthotropic shear buckling hygrothermal knockdown: (BNT_MD * BNT_CD^3)^0.25."""
    scalar = is_scalar_value(temperature_c) and is_scalar_value(relative_humidity_pct)
    res_md = mrowczynski_knockdown(flute, "BNT_MD", temperature_c, relative_humidity_pct)
    res_cd = mrowczynski_knockdown(flute, "BNT_CD", temperature_c, relative_humidity_pct)
    k_md = as_float64(res_md["factor"], "k_bnt_md")
    k_cd = as_float64(res_cd["factor"], "k_bnt_cd")
    factor = np.power(k_md * (k_cd**3), 0.25)
    return {
        "factor": maybe_scalar(factor, scalar),
        "warnings": list(res_md["warnings"]),
    }


def garbowski_panel_buckling(
    *,
    a_m: float | np.ndarray,
    b_m: float | np.ndarray,
    d11_nm: float | np.ndarray,
    d22_nm: float | np.ndarray,
    d12_nm: float | np.ndarray,
    d66_nm: float | np.ndarray,
    a44_n_per_m: float | np.ndarray,
    a55_n_per_m: float | np.ndarray,
    ect_n_per_m: float | np.ndarray,
    seydel_c_s: float = 3.65,
    max_modes: int = 6,
    flute: FluteType | str | None = None,
    temperature_c: float | np.ndarray | None = None,
    relative_humidity_pct: float | np.ndarray | None = None,
    coating_factor: float | np.ndarray = 1.0,
) -> dict[str, Any]:
    """Garbowski (2020) Eqs. 11-18 transverse-shear buckling + McKee ECT crushing + Seydel shear."""
    inputs = [a_m, b_m, d11_nm, d22_nm, d12_nm, d66_nm, a44_n_per_m, a55_n_per_m, ect_n_per_m]
    use_hygro = flute is not None and temperature_c is not None and relative_humidity_pct is not None
    if use_hygro:
        inputs.extend([temperature_c, relative_humidity_pct, coating_factor])
    scalar = all(is_scalar_value(v) for v in inputs)

    a = require_positive(a_m, "a_m")
    b = require_positive(b_m, "b_m")
    d11 = require_positive(d11_nm, "d11_nm")
    d22 = require_positive(d22_nm, "d22_nm")
    d12 = require_nonneg(d12_nm, "d12_nm")
    d66 = require_positive(d66_nm, "d66_nm")
    a44 = require_positive(a44_n_per_m, "a44_n_per_m")
    a55 = require_positive(a55_n_per_m, "a55_n_per_m")
    ect = require_positive(ect_n_per_m, "ect_n_per_m")

    hygro_warnings: list[Any] = []
    if use_hygro:
        assert flute is not None and temperature_c is not None and relative_humidity_pct is not None
        coat = require_positive(coating_factor, "cardboard.coating_factor")
        r_md = mrowczynski_knockdown(flute, "BNT_MD", temperature_c, relative_humidity_pct)
        r_cd = mrowczynski_knockdown(flute, "BNT_CD", temperature_c, relative_humidity_pct)
        r_sst = mrowczynski_knockdown(flute, "SST", temperature_c, relative_humidity_pct)
        r_ect = mrowczynski_knockdown(flute, "ECT", temperature_c, relative_humidity_pct)
        k_md = as_float64(r_md["factor"], "k_bnt_md") * coat
        k_cd = as_float64(r_cd["factor"], "k_bnt_cd") * coat
        k_sst = as_float64(r_sst["factor"], "k_sst") * coat
        k_ect = as_float64(r_ect["factor"], "k_ect") * coat
        hygro_warnings.extend(r_md["warnings"])
        d11_eff = d11 * k_md
        d22_eff = d22 * k_cd
        d12_eff = d12 * np.sqrt(k_md * k_cd)
        d66_eff = d66 * k_sst
        a44_eff = a44 * k_sst
        a55_eff = a55 * k_sst
        ect_eff = ect * k_ect
    else:
        d11_eff, d22_eff, d12_eff, d66_eff, a44_eff, a55_eff, ect_eff = (
            d11,
            d22,
            d12,
            d66,
            a44,
            a55,
            ect,
        )

    a_b, b_b, d11_dry_b, d22_dry_b = np.broadcast_arrays(a, b, d11, d22)
    a_b, b_b, d11_b, d22_b, d12_b, d66_b, a44_b, a55_b, ect_b = np.broadcast_arrays(
        a, b, d11_eff, d22_eff, d12_eff, d66_eff, a44_eff, a55_eff, ect_eff
    )
    beta = math.pi / b_b

    p_cr_modes = []
    for m in range(1, max_modes + 1):
        alpha = (m * math.pi) / a_b
        c2 = d11_b * (alpha**2) + d66_b * (beta**2)
        c3 = d66_b * (alpha**2) + d22_b * (beta**2)
        c4 = (d12_b + d66_b) * alpha * beta
        c1 = c2 * c3 - c4**2
        m_num = (
            d11_b * (alpha**4)
            + 2.0 * (d12_b + 2.0 * d66_b) * (alpha**2) * (beta**2)
            + d22_b * (beta**4)
            + ((alpha**2) / a44_b + (beta**2) / a55_b) * c1
        )
        n_den = 1.0 + c1 / (a44_b * a55_b) + c2 / a55_b + c3 / a44_b
        p_cr_m = (1.0 / (alpha**2)) * (m_num / n_den)
        p_cr_modes.append(p_cr_m)

    stacked = np.stack(p_cr_modes, axis=0)
    best_idx = np.argmin(stacked, axis=0)
    p_cr = np.min(stacked, axis=0)

    # Garbowski Eq. (1)-(3) combined crushing + buckling
    p_f = np.where(
        ect_b > p_cr,
        0.5 * np.power(ect_b, 0.75) * np.power(p_cr, 0.25),
        0.5 * ect_b,
    )

    # Seydel (1933) dry orthotropic shear buckling N_xy,cr,dry [N/m]
    n_xy_cr_dry = (4.0 * seydel_c_s / (b_b**2)) * np.power(d11_dry_b * (d22_dry_b**3), 0.25)

    warnings = check_equation_bounds(
        "L1_STRUCT_CARDBOARD_GARBOWSKI",
        {"panel_aspect": a_b / b_b},
        subsystem="cardboard",
    )
    warnings.extend(hygro_warnings)

    return {
        "p_cr_n_per_m": maybe_scalar(p_cr, scalar),
        "p_f_n_per_m": maybe_scalar(p_f, scalar),
        "n_xy_cr_dry_n_per_m": maybe_scalar(n_xy_cr_dry, scalar),
        "critical_mode_m": int(best_idx + 1) if scalar else (best_idx + 1),
        "warnings": warnings,
    }


def compute_bolted_joint_sf(
    *,
    force_ult_n: float | np.ndarray,
    d_pin_m: float | np.ndarray,
    t_joint_m: float | np.ndarray,
    e_edge_m: float | np.ndarray,
    w_tab_m: float | np.ndarray,
    n_bolts: int,
    n_shear: int,
    sbear_allow_pa: float | np.ndarray,
    shear_allow_pa: float | np.ndarray,
    tens_allow_pa: float | np.ndarray,
    clearance_ratio: float | np.ndarray = 0.02,
) -> dict[str, Any]:
    """ASTM D5961 / Zhang (2026) bearing, shear-out, and net-tension safety factors."""
    if n_bolts < 1:
        raise PhysicsValidationError(f"n_bolts must be >= 1, got {n_bolts}")
    if n_shear not in (1, 2):
        raise PhysicsValidationError(f"n_shear must be 1 or 2, got {n_shear}")

    inputs = [force_ult_n, d_pin_m, t_joint_m, e_edge_m, w_tab_m, sbear_allow_pa, shear_allow_pa, tens_allow_pa]
    scalar = all(is_scalar_value(v) for v in inputs)

    f_u = require_positive(force_ult_n, "force_ult_n")
    dp = require_positive(d_pin_m, "d_pin_m")
    tj = require_positive(t_joint_m, "t_joint_m")
    ee = require_positive(e_edge_m, "e_edge_m")
    wt = require_positive(w_tab_m, "w_tab_m")
    sb = require_positive(sbear_allow_pa, "sbear_allow_pa")
    sa = require_positive(shear_allow_pa, "shear_allow_pa")
    ta = require_positive(tens_allow_pa, "tens_allow_pa")
    clr = require_nonneg(clearance_ratio, "clearance_ratio")

    if bool(np.any(wt <= dp)):
        raise PhysicsValidationError("Joint tab width w_tab_m must exceed d_pin_m")

    denom_planes = float(n_bolts * n_shear)
    sigma_bear = f_u / (denom_planes * dp * tj)
    tau_so = f_u / (2.0 * denom_planes * ee * tj)
    sigma_nt = f_u / (denom_planes * (wt - dp) * tj)

    sf_bear = sb / sigma_bear
    sf_shear_out = sa / tau_so
    sf_net_tension = ta / sigma_nt
    sf_min = np.minimum(sf_bear, np.minimum(sf_shear_out, sf_net_tension))

    warnings = check_equation_bounds(
        "L1_JOINTS_BOLTED_ANISOTROPIC",
        {"clearance_ratio": clr},
        subsystem="joints",
    )

    return {
        "sigma_bear_pa": maybe_scalar(sigma_bear, scalar),
        "tau_so_pa": maybe_scalar(tau_so, scalar),
        "sigma_nt_pa": maybe_scalar(sigma_nt, scalar),
        "sf_bear": maybe_scalar(sf_bear, scalar),
        "sf_shear_out": maybe_scalar(sf_shear_out, scalar),
        "sf_net_tension": maybe_scalar(sf_net_tension, scalar),
        "sf_min": maybe_scalar(sf_min, scalar),
        "warnings": warnings,
    }


def compute_structures_batch(
    *,
    w_act_kg: float | np.ndarray,
    m_wing_kg: float | np.ndarray,
    m_batt_kg: float | np.ndarray,
    payload_kg: float | np.ndarray,
    span_m: float | np.ndarray,
    c_r_m: float | np.ndarray,
    mac_m: float | np.ndarray,
    s_w_m2: float | np.ndarray,
    s_h_m2: float | np.ndarray,
    s_v_m2: float | np.ndarray,
    l_h_m: float | np.ndarray,
    y_batt_m: float | np.ndarray,
    rib_spacing_m: float | np.ndarray,
    cm0: float | np.ndarray,
    v_cruise_ms: float | np.ndarray,
    v_dive_ratio: float | np.ndarray,
    rho_kg_m3: float | np.ndarray,
    temperature_c: float | np.ndarray,
    relative_humidity_pct: float | np.ndarray = 50.0,
    spar_od_m: float | np.ndarray,
    spar_thickness_m: float | np.ndarray,
    spar_e_pa: float | np.ndarray,
    spar_xc_pa: float | np.ndarray,
    spar_s_pa: float | np.ndarray,
    spar_k_hoop: float | np.ndarray,
    spar_nu12: float | np.ndarray,
    spar_sbear_pa: float | np.ndarray,
    boom_od_m: float | np.ndarray,
    boom_thickness_m: float | np.ndarray,
    boom_length_m: float | np.ndarray,
    boom_g_pa: float | np.ndarray,
    boom_sig_pa: float | np.ndarray,
    boom_tau_pa: float | np.ndarray,
    n_ult_applied: float | np.ndarray,
    sf_ult: float | np.ndarray,
    flute: FluteType,
    cardboard_d11_nm: float | np.ndarray,
    cardboard_d22_nm: float | np.ndarray,
    cardboard_d12_nm: float | np.ndarray,
    cardboard_d66_nm: float | np.ndarray,
    cardboard_a44_n_per_m: float | np.ndarray,
    cardboard_a55_n_per_m: float | np.ndarray,
    cardboard_ect_n_per_m: float | np.ndarray,
    cardboard_k_hum80_l0: float | np.ndarray,
    cardboard_k_hum90_l0: float | np.ndarray,
    cardboard_coating_factor: float | np.ndarray,
    dbox_area_factor: float,
    seydel_c_s: float,
    d_pin_m: float,
    t_joint_m: float,
    e_edge_m: float,
    w_tab_m: float,
    n_bolts: int,
    n_shear: int,
    clearance_ratio: float,
    cfrp_shear_allow_pa: float,
    cfrp_tens_allow_pa: float,
    cfpetg_uts_xy_pa: float,
    cfpetg_uts_z_pa: float,
    cfpetg_n_lugs: int,
    cfpetg_lug_area_m2: float,
    landing_load_g: float,
    m_root_ult_override: float | np.ndarray | None = None,
    t_root_ult_override: float | np.ndarray | None = None,
    v_root_ult_override: float | np.ndarray | None = None,
    delta_l_ht_gust_n: float | np.ndarray = 0.0,
    l_vt_gust_n: float | np.ndarray = 0.0,
    tail_type: TailType = "conventional",
    boom_layout: BoomLayout = "single_boom",
    y_boom_m: float | np.ndarray | None = None,
    skin_mode: SkinMode = "corrugated_cardboard",
    rigid_t_skin_m: float | np.ndarray = 0.0005,
    rigid_tau_allow_pa: float | np.ndarray = 35.0e6,
    rigid_e_skin_pa: float | np.ndarray = 14.0e9,
    rigid_nu_skin: float | np.ndarray = 0.25,
    rigid_dbox_area_factor: float | np.ndarray = 0.065,
    fidelity_structures: FidelityLevel = "L1",
    fidelity_cardboard: FidelityLevel = "L1",
    fidelity_joints: FidelityLevel = "L1",
) -> dict[str, Any]:
    """Vectorized structures, skin buckling/shear, and bolted/printed joint solver."""
    scalar = (
        is_scalar_value(w_act_kg)
        and is_scalar_value(span_m)
        and is_scalar_value(rho_kg_m3)
        and is_scalar_value(temperature_c)
        and is_scalar_value(relative_humidity_pct)
        and is_scalar_value(cardboard_d11_nm)
        and is_scalar_value(rigid_t_skin_m)
        and is_scalar_value(rigid_tau_allow_pa)
        and (y_boom_m is None or is_scalar_value(y_boom_m))
    )

    w_act = require_positive(w_act_kg, "w_act_kg")
    mw = require_nonneg(m_wing_kg, "m_wing_kg")
    mb = require_nonneg(m_batt_kg, "m_batt_kg")
    mpay = require_nonneg(payload_kg, "payload_kg")
    b = require_positive(span_m, "span_m")
    cr = require_positive(c_r_m, "c_r_m")
    mac = require_positive(mac_m, "mac_m")
    sw = require_positive(s_w_m2, "s_w_m2")
    if tail_type == "tailless":
        sh = require_nonneg(s_h_m2, "s_h_m2")
        sv = require_nonneg(s_v_m2, "s_v_m2")
        lh = as_float64(l_h_m, "l_h_m")
    else:
        sh = require_positive(s_h_m2, "s_h_m2")
        sv = require_positive(s_v_m2, "s_v_m2")
        lh = require_positive(l_h_m, "l_h_m")
    yb = require_nonneg(y_batt_m, "y_batt_m")
    b_rib = require_positive(rib_spacing_m, "rib_spacing_m")
    v_cr = require_positive(v_cruise_ms, "v_cruise_ms")
    vd_rat = require_positive(v_dive_ratio, "v_dive_ratio")
    rho = require_positive(rho_kg_m3, "rho_kg_m3")
    t_c = as_float64(temperature_c, "temperature_c")
    rh_pct = as_float64(relative_humidity_pct, "relative_humidity_pct")
    if bool(np.any((rh_pct < 0.0) | (rh_pct > 100.0))):
        raise PhysicsValidationError("relative_humidity_pct must be in [0, 100]%")
    n_ult = require_positive(n_ult_applied, "n_ult_applied")
    sfu = require_positive(sf_ult, "sf_ult")

    spar_sec = compute_tube_section(spar_od_m, spar_thickness_m)
    i_spar = as_float64(spar_sec["i_xx"], "i_spar")
    r_o_spar = as_float64(spar_sec["r_o"], "r_o_spar")
    r_mid_spar = as_float64(spar_sec["r_mid"], "r_mid_spar")
    a_spar = as_float64(spar_sec["area"], "a_spar")

    q_dive = 0.5 * rho * ((v_cr * vd_rat) ** 2)

    if m_root_ult_override is not None:
        m_root_ult = as_float64(m_root_ult_override, "m_root_ult")
    else:
        m_root_ult = (
            0.5 * w_act * G0_MS2 * n_ult * (0.5 * b * 4.0 / (3.0 * math.pi))
            - 0.5 * (mw + mb) * G0_MS2 * n_ult * yb
        )

    if t_root_ult_override is not None:
        t_root_ult = as_float64(t_root_ult_override, "t_root_ult")
    else:
        t_root_ult = (
            0.5 * q_dive * sw * mac * np.abs(as_float64(cm0, "cm0")) * sfu
            + 0.5 * w_act * G0_MS2 * n_ult * (0.05 * mac)
        )

    if v_root_ult_override is not None:
        v_root_ult = as_float64(v_root_ult_override, "v_root_ult")
    else:
        v_root_ult = 0.5 * (w_act - mw - mb) * G0_MS2 * n_ult

    sigma_spar_pa = m_root_ult * r_o_spar / i_spar
    tau_spar_pa = t_root_ult * r_o_spar / (2.0 * i_spar) + 2.0 * v_root_ult / a_spar
    sigma_spar_mpa = sigma_spar_pa / 1.0e6
    tau_spar_mpa = tau_spar_pa / 1.0e6

    xc_pa = require_positive(spar_xc_pa, "spar_xc_pa")
    s_pa = require_positive(spar_s_pa, "spar_s_pa")
    sf_spar = 1.0 / np.sqrt((sigma_spar_pa / xc_pa) ** 2 + (tau_spar_pa / s_pa) ** 2)

    e_sp = require_positive(spar_e_pa, "spar_e_pa")
    t_sp = require_positive(spar_thickness_m, "spar_thickness_m")
    k_hoop = require_positive(spar_k_hoop, "spar_k_hoop")
    nu12 = require_nonneg(spar_nu12, "spar_nu12")
    sigma_buck_crit = (
        0.605
        * e_sp
        * (t_sp / r_mid_spar)
        * np.sqrt(k_hoop)
        / np.sqrt(1.0 - (nu12**2) * k_hoop)
        * 0.55
    )
    sf_buck = sigma_buck_crit / sigma_spar_pa

    # Tail boom
    warnings: list[Any] = []
    if tail_type == "tailless":
        boom_zero = np.zeros_like(sigma_spar_pa + 0.0 * q_dive, dtype=np.float64)
        m_boom_ult = boom_zero
        t_boom_ult = boom_zero
        theta_boom_deg = boom_zero
        sf_boom = boom_zero
    else:
        boom_sec = compute_tube_section(boom_od_m, boom_thickness_m)
        i_boom = as_float64(boom_sec["i_xx"], "i_boom")
        j_boom = as_float64(boom_sec["j_polar"], "j_boom")
        r_o_boom = as_float64(boom_sec["r_o"], "r_o_boom")
        l_boom = require_positive(boom_length_m, "boom_length_m")
        g_boom = require_positive(boom_g_pa, "boom_g_pa")
        sig_boom_allow = require_positive(boom_sig_pa, "boom_sig_pa")
        tau_boom_allow = require_positive(boom_tau_pa, "boom_tau_pa")

        m_h_man = q_dive * sh * 0.45 * lh * 0.8
        m_v_man = q_dive * sv * 0.5 * lh * 0.8
        if fidelity_structures != "L0":
            m_h_use = np.maximum(m_h_man, as_float64(delta_l_ht_gust_n, "delta_l_ht_gust_n") * lh * 0.8)
            m_v_use = np.maximum(m_v_man, as_float64(l_vt_gust_n, "l_vt_gust_n") * lh * 0.8)
        else:
            m_h_use = m_h_man
            m_v_use = m_v_man

        m_total_ult = np.sqrt(m_h_use**2 + m_v_use**2) * sfu
        t_tail_ult = q_dive * sv * 0.5 * 0.18 * sfu
        if fidelity_structures != "L0":
            t_tail_ult = np.maximum(t_tail_ult, as_float64(l_vt_gust_n, "l_vt_gust_n") * 0.18 * sfu)

        if boom_layout == "twin_boom":
            y_boom = 0.25 * b if y_boom_m is None else as_float64(y_boom_m, "y_boom_m")
            if bool(np.any((y_boom <= 0.0) | (y_boom >= 0.5 * b))):
                raise PhysicsValidationError(
                    "y_boom_m must satisfy 0 < y_boom_m < 0.5 * span_m for twin_boom layout"
                )
            if fidelity_structures != "L0":
                warnings.extend(
                    check_equation_bounds(
                        "L1_TWIN_BOOM_LOADS",
                        {"y_boom_ratio": y_boom / b},
                        subsystem="structures",
                    )
                )
            m_boom_ult = 0.60 * m_total_ult + (t_tail_ult / (2.0 * y_boom)) * l_boom
            t_boom_ult = 0.60 * 0.5 * t_tail_ult
        else:
            m_boom_ult = m_total_ult
            t_boom_ult = t_tail_ult

        theta_boom_deg = np.rad2deg((t_boom_ult / sfu) * l_boom / (g_boom * j_boom))
        sigma_boom_pa = m_boom_ult * r_o_boom / i_boom
        tau_boom_pa = t_boom_ult * r_o_boom / j_boom
        sf_boom = 1.0 / np.sqrt((sigma_boom_pa / sig_boom_allow) ** 2 + (tau_boom_pa / tau_boom_allow) ** 2)

    # Wing skin: composite/rigid vs corrugated cardboard (checked before L0 cardboard branch)
    sf_skin_rigid_out: float | np.ndarray | None
    if skin_mode == "composite_or_rigid":
        t_skin = require_positive(rigid_t_skin_m, "rigid_t_skin_m")
        tau_allow = require_positive(rigid_tau_allow_pa, "rigid_tau_allow_pa")
        e_skin = require_positive(rigid_e_skin_pa, "rigid_e_skin_pa")
        nu_skin = require_nonneg(rigid_nu_skin, "rigid_nu_skin")
        if bool(np.any(nu_skin >= 0.5)):
            raise PhysicsValidationError("rigid_nu_skin must be < 0.5")
        dbox_rigid = require_positive(rigid_dbox_area_factor, "rigid_dbox_area_factor")

        a_cell = dbox_rigid * (cr**2)
        q_ult = t_root_ult / (2.0 * a_cell)
        tau_skin = q_ult / t_skin
        sf_mat = tau_allow / tau_skin
        tau_cr = (
            5.34
            * (math.pi**2)
            * e_skin
            / (12.0 * (1.0 - nu_skin**2))
            * ((t_skin / b_rib) ** 2)
        )
        sf_skin_rigid_arr = np.minimum(sf_mat, tau_cr / tau_skin)

        k_hum80 = np.ones_like(sf_skin_rigid_arr, dtype=np.float64)
        k_hum90 = np.ones_like(sf_skin_rigid_arr, dtype=np.float64)
        k_hum_env = np.ones_like(sf_skin_rigid_arr, dtype=np.float64)
        sf_skin_80 = sf_skin_rigid_arr
        sf_skin_90 = sf_skin_rigid_arr
        sf_skin_env = sf_skin_rigid_arr
        n_xy_cr_dry = np.broadcast_to(tau_cr * t_skin, sf_skin_rigid_arr.shape)
        p_cr_garb = np.zeros_like(sf_skin_rigid_arr, dtype=np.float64)
        p_f_mckee = np.zeros_like(sf_skin_rigid_arr, dtype=np.float64)

        if fidelity_cardboard != "L0":
            warnings.extend(
                check_equation_bounds(
                    "L1_RIGID_SKIN_SHEAR",
                    {"t_skin_m": t_skin},
                    subsystem="structures",
                )
            )
        sf_skin_rigid_out = maybe_scalar(sf_skin_rigid_arr, scalar)
    else:
        q_ult = t_root_ult / (2.0 * (dbox_area_factor * (cr**2)))
        garb = garbowski_panel_buckling(
            a_m=cr,
            b_m=b_rib,
            d11_nm=cardboard_d11_nm,
            d22_nm=cardboard_d22_nm,
            d12_nm=cardboard_d12_nm,
            d66_nm=cardboard_d66_nm,
            a44_n_per_m=cardboard_a44_n_per_m,
            a55_n_per_m=cardboard_a55_n_per_m,
            ect_n_per_m=cardboard_ect_n_per_m,
            seydel_c_s=seydel_c_s,
            flute=None if fidelity_cardboard == "L0" else flute,
            temperature_c=None if fidelity_cardboard == "L0" else t_c,
            relative_humidity_pct=None if fidelity_cardboard == "L0" else rh_pct,
            coating_factor=1.0 if fidelity_cardboard == "L0" else cardboard_coating_factor,
        )
        n_xy_cr_dry = as_float64(garb["n_xy_cr_dry_n_per_m"], "n_xy_cr_dry")
        p_cr_garb = as_float64(garb["p_cr_n_per_m"], "p_cr_garbowski")
        p_f_mckee = as_float64(garb["p_f_n_per_m"], "p_f_mckee")
        warnings.extend(garb["warnings"])

        if fidelity_cardboard == "L0":
            k_hum80 = as_float64(cardboard_k_hum80_l0, "k_hum80_l0")
            k_hum90 = as_float64(cardboard_k_hum90_l0, "k_hum90_l0")
            k_hum_env = np.interp(rh_pct, [50.0, 80.0, 90.0], [1.0, float(k_hum80), float(k_hum90)])
        else:
            coat = require_positive(cardboard_coating_factor, "cardboard.coating_factor")
            kh80_res = _seydel_knockdown(flute, t_c, 80.0)
            kh90_res = _seydel_knockdown(flute, t_c, 90.0)
            khenv_res = _seydel_knockdown(flute, t_c, rh_pct)
            k_hum80 = as_float64(kh80_res["factor"], "k_hum80") * coat
            k_hum90 = as_float64(kh90_res["factor"], "k_hum90") * coat
            k_hum_env = as_float64(khenv_res["factor"], "k_hum_env") * coat
            warnings.extend(kh80_res["warnings"])
            warnings.extend(kh90_res["warnings"])

        sf_skin_80 = (n_xy_cr_dry * k_hum80) / q_ult
        sf_skin_90 = (n_xy_cr_dry * k_hum90) / q_ult
        sf_skin_env = (n_xy_cr_dry * k_hum_env) / q_ult
        sf_skin_rigid_out = None

    # Bolted & CF-PETG printed joints
    f_root_joint_ult = 0.5 * w_act * G0_MS2 * n_ult
    j_res = compute_bolted_joint_sf(
        force_ult_n=f_root_joint_ult,
        d_pin_m=d_pin_m,
        t_joint_m=t_joint_m,
        e_edge_m=e_edge_m,
        w_tab_m=w_tab_m,
        n_bolts=n_bolts,
        n_shear=n_shear,
        sbear_allow_pa=spar_sbear_pa,
        shear_allow_pa=cfrp_shear_allow_pa,
        tens_allow_pa=cfrp_tens_allow_pa,
        clearance_ratio=clearance_ratio,
    )
    sf_bear = as_float64(j_res["sf_bear"], "sf_bear")
    sf_shear_out = as_float64(j_res["sf_shear_out"], "sf_shear_out")
    sf_net_tension = as_float64(j_res["sf_net_tension"], "sf_net_tension")
    warnings.extend(j_res["warnings"])

    sigma_lug = (w_act * G0_MS2 * landing_load_g * sfu / float(cfpetg_n_lugs)) / cfpetg_lug_area_m2
    sf_petg_xy = cfpetg_uts_xy_pa / sigma_lug
    sf_petg_z = cfpetg_uts_z_pa / sigma_lug

    if fidelity_joints == "L0":
        sf_joints = np.minimum(sf_bear, sf_petg_xy)
    else:
        sf_joints = np.minimum.reduce([sf_bear, sf_shear_out, sf_net_tension, sf_petg_xy, sf_petg_z])

    f_rail_n = mpay * G0_MS2 * landing_load_g * sfu

    return {
        "m_root_ult_nm": maybe_scalar(m_root_ult, scalar),
        "t_root_ult_nm": maybe_scalar(t_root_ult, scalar),
        "i_spar_m4": maybe_scalar(i_spar, scalar),
        "sigma_spar_mpa": maybe_scalar(sigma_spar_mpa, scalar),
        "tau_spar_mpa": maybe_scalar(tau_spar_mpa, scalar),
        "sf_spar": maybe_scalar(sf_spar, scalar),
        "sf_buck": maybe_scalar(sf_buck, scalar),
        "m_boom_ult_nm": maybe_scalar(m_boom_ult, scalar),
        "t_boom_ult_nm": maybe_scalar(t_boom_ult, scalar),
        "theta_boom_deg": maybe_scalar(theta_boom_deg, scalar),
        "sf_boom": maybe_scalar(sf_boom, scalar),
        "q_ult_n_per_m": maybe_scalar(q_ult, scalar),
        "n_xy_cr_dry_n_per_m": maybe_scalar(n_xy_cr_dry, scalar),
        "p_cr_garbowski_n_per_m": maybe_scalar(p_cr_garb, scalar),
        "p_f_mckee_n_per_m": maybe_scalar(p_f_mckee, scalar),
        "k_hum_80": maybe_scalar(k_hum80, scalar),
        "k_hum_90": maybe_scalar(k_hum90, scalar),
        "k_hum_env": maybe_scalar(k_hum_env, scalar),
        "k_hum_ambient": maybe_scalar(k_hum_env, scalar),
        "sf_skin_80": maybe_scalar(sf_skin_80, scalar),
        "sf_skin_90": maybe_scalar(sf_skin_90, scalar),
        "sf_skin_env": maybe_scalar(sf_skin_env, scalar),
        "sf_skin_ambient": maybe_scalar(sf_skin_env, scalar),
        "sf_skin_rigid": sf_skin_rigid_out,
        "sf_bear": maybe_scalar(sf_bear, scalar),
        "sf_shear_out": maybe_scalar(sf_shear_out, scalar),
        "sf_net_tension": maybe_scalar(sf_net_tension, scalar),
        "sf_petg_xy": maybe_scalar(sf_petg_xy, scalar),
        "sf_petg_z": maybe_scalar(sf_petg_z, scalar),
        "sf_joints": maybe_scalar(sf_joints, scalar),
        "f_rail_n": maybe_scalar(f_rail_n, scalar),
        "warnings": warnings,
    }


def compute_structures(
    spec: AircraftSpec,
    atm: dict[str, Any],
    geom: dict[str, Any],
    mass_cg: dict[str, float],
    loads: dict[str, Any],
    fidelity_structures: FidelityLevel = "L1",
    fidelity_cardboard: FidelityLevel = "L1",
    fidelity_joints: FidelityLevel = "L1",
) -> dict[str, Any]:
    """High-level structures wrapper for AircraftSpec."""
    sch = loads["schrenk"]
    t_joint = spec.joints.t_joint_m if spec.joints.t_joint_m is not None else spec.structure.spar_thickness_m

    return compute_structures_batch(
        w_act_kg=mass_cg["w_act_kg"],
        m_wing_kg=mass_cg["m_wing_kg"],
        m_batt_kg=mass_cg["m_batt_kg"],
        payload_kg=mass_cg["payload_kg"],
        span_m=spec.wing.span_m,
        c_r_m=geom["c_r"],
        mac_m=geom["mac"],
        s_w_m2=geom["s_w"],
        s_h_m2=geom["s_h"],
        s_v_m2=geom["s_v"],
        l_h_m=spec.tail.arm_h_m,
        y_batt_m=spec.wing.y_batt_m,
        rib_spacing_m=spec.wing.rib_spacing_m,
        cm0=spec.airfoil.cm0,
        v_cruise_ms=spec.mission.v_cruise_ms,
        v_dive_ratio=spec.mission.v_dive_ratio,
        rho_kg_m3=atm["rho"],
        temperature_c=spec.mission.temperature_c,
        relative_humidity_pct=spec.mission.relative_humidity_pct,
        spar_od_m=spec.structure.spar_od_m,
        spar_thickness_m=spec.structure.spar_thickness_m,
        spar_e_pa=spec.structure.spar_e_pa,
        spar_xc_pa=spec.structure.spar_xc_pa,
        spar_s_pa=spec.structure.spar_s_pa,
        spar_k_hoop=spec.structure.spar_k_hoop,
        spar_nu12=spec.structure.spar_nu12,
        spar_sbear_pa=spec.structure.spar_sbear_pa,
        boom_od_m=spec.structure.boom_od_m,
        boom_thickness_m=spec.structure.boom_thickness_m,
        boom_length_m=spec.structure.boom_length_m,
        boom_g_pa=spec.structure.boom_g_pa,
        boom_sig_pa=spec.structure.boom_sig_pa,
        boom_tau_pa=spec.structure.boom_tau_pa,
        n_ult_applied=loads["n_ult_applied"],
        sf_ult=spec.structure.sf_ult,
        flute=spec.cardboard.flute,
        cardboard_d11_nm=spec.cardboard.d11_nm,
        cardboard_d22_nm=spec.cardboard.d22_nm,
        cardboard_d12_nm=spec.cardboard.d12_nm,
        cardboard_d66_nm=spec.cardboard.d66_nm,
        cardboard_a44_n_per_m=spec.cardboard.a44_n_per_m,
        cardboard_a55_n_per_m=spec.cardboard.a55_n_per_m,
        cardboard_ect_n_per_m=spec.cardboard.ect_n_per_m,
        cardboard_k_hum80_l0=spec.cardboard.k_hum80_l0,
        cardboard_k_hum90_l0=spec.cardboard.k_hum90_l0,
        cardboard_coating_factor=spec.cardboard.coating_factor,
        dbox_area_factor=spec.cardboard.dbox_area_factor,
        seydel_c_s=spec.cardboard.seydel_c_s,
        d_pin_m=spec.joints.d_pin_m,
        t_joint_m=t_joint,
        e_edge_m=spec.joints.e_edge_m,
        w_tab_m=spec.joints.w_tab_m,
        n_bolts=spec.joints.n_bolts,
        n_shear=spec.joints.n_shear,
        clearance_ratio=spec.joints.clearance_ratio,
        cfrp_shear_allow_pa=spec.joints.cfrp_shear_allow_pa,
        cfrp_tens_allow_pa=spec.joints.cfrp_tens_allow_pa,
        cfpetg_uts_xy_pa=spec.joints.cfpetg_uts_xy_pa,
        cfpetg_uts_z_pa=spec.joints.cfpetg_uts_z_pa,
        cfpetg_n_lugs=spec.joints.cfpetg_n_lugs,
        cfpetg_lug_area_m2=spec.joints.cfpetg_lug_area_m2,
        landing_load_g=spec.joints.landing_load_g,
        m_root_ult_override=None if fidelity_structures == "L0" else sch["m_root_ult_nm"],
        t_root_ult_override=None if fidelity_structures == "L0" else sch["t_root_ult_nm"],
        v_root_ult_override=None if fidelity_structures == "L0" else sch["v_root_ult_n"],
        delta_l_ht_gust_n=loads["delta_l_ht_n"],
        l_vt_gust_n=loads["l_vt_n"],
        tail_type=spec.tail.tail_type,
        boom_layout=spec.structure.boom_layout,
        y_boom_m=spec.structure.y_boom_m,
        skin_mode=spec.structure.skin_mode,
        rigid_t_skin_m=spec.rigid_skin.t_skin_m,
        rigid_tau_allow_pa=spec.rigid_skin.tau_allow_pa,
        rigid_e_skin_pa=spec.rigid_skin.E_skin_pa,
        rigid_nu_skin=spec.rigid_skin.nu_skin,
        rigid_dbox_area_factor=spec.rigid_skin.dbox_area_factor,
        fidelity_structures=fidelity_structures,
        fidelity_cardboard=fidelity_cardboard,
        fidelity_joints=fidelity_joints,
    )
