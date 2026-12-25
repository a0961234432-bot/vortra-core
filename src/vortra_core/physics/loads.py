"""Discrete Schrenk spanwise wing loads (Gap 6) and ASTM F3116-24 gust V-n envelope (Gap 7)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.integrate import simpson

from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.atmosphere import (
    G0_MS2,
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)
from vortra_core.rag.registry import check_equation_bounds
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel, TailType

RHO_SL_ISA: float = 1.225


def _cumtrapz_inward(y_vals: np.ndarray, x_vals: np.ndarray) -> np.ndarray:
    """Integrate y_vals from tip (index -1) inward to root (index 0) along x_vals."""
    out = np.zeros_like(y_vals, dtype=np.float64)
    if len(x_vals) < 2:
        return out
    dx = np.diff(x_vals)
    seg = 0.5 * (y_vals[:-1] + y_vals[1:]) * dx
    out[:-1] = np.cumsum(seg[::-1])[::-1]
    return out


def _cumtrapz_outward(y_vals: np.ndarray, x_vals: np.ndarray) -> np.ndarray:
    """Integrate y_vals from root (index 0) outward to tip (index -1) along x_vals."""
    out = np.zeros_like(y_vals, dtype=np.float64)
    if len(x_vals) < 2:
        return out
    dx = np.diff(x_vals)
    seg = 0.5 * (y_vals[:-1] + y_vals[1:]) * dx
    out[1:] = np.cumsum(seg)
    return out


def compute_schrenk_loads(
    *,
    span_m: float,
    aspect_ratio: float,
    taper_ratio: float,
    weight_n: float,
    n_ult: float,
    m_wing_kg: float,
    m_batt_kg: float,
    y_batt_m: float,
    cm0: float,
    q_dive_pa: float,
    s_w_m2: float,
    mac_m: float,
    sf_ult: float = 1.5,
    x_spar_xc: float = 0.30,
    e_spar_pa: float = 65.0e9,
    i_spar_m4: float = 9.588926177e-9,
    skin_thickness_m: float = 2.85e-3,
    skin_d66_nm: float = 0.6022,
    dbox_area_factor: float = 0.065,
    g_skin_eff_override: float | None = None,
    n_int: int = 40,
) -> dict[str, Any]:
    """Compute Schrenk discrete spanwise V(y), M(y), tip deflection, and wing twist.

    Integrates on an even refined grid (n_int >= 20, default 40) so Trapezoidal vs
    Composite Simpson's 1/3 root moment residual stays < 0.5%, and downsamples to
    10 spanwise panels (11 nodes) for reporting.
    """
    if not isinstance(n_int, int) or n_int < 20 or n_int % 2 != 0:
        raise PhysicsValidationError(f"n_int must be an even integer >= 20, got {n_int}")
    if n_int % 10 != 0:
        raise PhysicsValidationError(f"n_int must be divisible by 10 for 10-station output, got {n_int}")

    b = float(require_positive(span_m, "span_m"))
    ar = float(require_positive(aspect_ratio, "aspect_ratio"))
    lam = float(require_positive(taper_ratio, "taper_ratio"))
    w_n = float(require_positive(weight_n, "weight_n"))
    nu = float(require_positive(n_ult, "n_ult"))
    mw = float(require_nonneg(m_wing_kg, "m_wing_kg"))
    mb = float(require_nonneg(m_batt_kg, "m_batt_kg"))
    yb = float(require_nonneg(y_batt_m, "y_batt_m"))
    qd = float(require_positive(q_dive_pa, "q_dive_pa"))
    sw = float(require_positive(s_w_m2, "s_w_m2"))
    float(require_positive(mac_m, "mac_m"))
    e_sp = float(require_positive(e_spar_pa, "e_spar_pa"))
    i_sp = float(require_positive(i_spar_m4, "i_spar_m4"))
    h_sk = float(require_positive(skin_thickness_m, "skin_thickness_m"))
    d66 = float(require_positive(skin_d66_nm, "skin_d66_nm"))

    half_b = 0.5 * b
    y = np.linspace(0.0, half_b, n_int + 1, dtype=np.float64)
    c_r = 2.0 * (b / ar) / (1.0 + lam)
    c_y = c_r * (1.0 - (1.0 - lam) * (y / half_b))
    c_ell = (4.0 * sw / (math.pi * b)) * np.sqrt(np.maximum(0.0, 1.0 - (y / half_b) ** 2))
    c_sch = 0.5 * (c_y + c_ell)

    half_lift_ult = 0.5 * w_n * nu
    l_y = c_sch * (half_lift_ult / float(np.trapezoid(c_sch, y)))

    half_wing_wt_ult = 0.5 * mw * G0_MS2 * nu
    w_wing_y = c_y * (half_wing_wt_ult / float(np.trapezoid(c_y, y)))
    p_net = l_y - w_wing_y

    v_dist = _cumtrapz_inward(p_net, y)
    m_dist = _cumtrapz_inward(v_dist, y)

    f_batt_half = 0.5 * mb * G0_MS2 * nu
    v_total = v_dist - np.where(y <= yb + 1e-12, f_batt_half, 0.0)
    m_total = m_dist - np.maximum(0.0, yb - y) * f_batt_half

    m_trapz_root = float(np.trapezoid(v_dist, y)) - f_batt_half * yb
    m_simpson_root = float(simpson(v_dist, x=y)) - f_batt_half * yb
    if abs(m_simpson_root) > 1e-12:
        quad_diff_pct = abs(m_simpson_root - m_trapz_root) / abs(m_simpson_root) * 100.0
    else:
        quad_diff_pct = 0.0

    # Euler-Bernoulli spar bending deflection
    curvature = m_total / (e_sp * i_sp)
    slope_bend = _cumtrapz_outward(curvature, y)
    tip_deflection_m = float(np.trapezoid(slope_bend, y))

    # D-box torsion and twist
    t_aero_dist = qd * (c_y**2) * abs(float(cm0)) * sf_ult
    t_ecc_dist = l_y * (x_spar_xc - 0.25) * c_y
    t_total = _cumtrapz_inward(t_aero_dist + t_ecc_dist, y)

    if g_skin_eff_override is not None:
        g_skin_eff = float(require_positive(g_skin_eff_override, "g_skin_eff_override"))
    else:
        g_skin_eff = 12.0 * d66 / (h_sk**3)
    a_m_y = dbox_area_factor * (c_y**2)
    j_dbox_y = 4.0 * (a_m_y**2) * h_sk / (2.2 * c_y)
    twist_rate = t_total / (g_skin_eff * j_dbox_y)
    wing_twist_deg = float(np.rad2deg(np.trapezoid(twist_rate, y)))

    stride = n_int // 10
    warnings = check_equation_bounds("L1_LOADS_SCHRENK_DISCRETE", {"taper_ratio": lam}, subsystem="structures")

    return {
        "y_stations_m": [float(v) for v in y[::stride]],
        "c_schrenk_m": [float(v) for v in c_sch[::stride]],
        "shear_n": [float(v) for v in v_total[::stride]],
        "moment_nm": [float(v) for v in m_total[::stride]],
        "m_root_ult_nm": float(m_total[0]),
        "t_root_ult_nm": float(t_total[0]),
        "v_root_ult_n": float(v_total[0]),
        "moment_simpson_nm": m_simpson_root,
        "moment_trapz_nm": m_trapz_root,
        "quadrature_diff_pct": float(quad_diff_pct),
        "tip_deflection_m": tip_deflection_m,
        "wing_twist_deg": wing_twist_deg,
        "warnings": warnings,
    }


def compute_astm_gust_vn(
    *,
    weight_n: float | np.ndarray,
    s_w_m2: float | np.ndarray,
    mac_m: float | np.ndarray,
    cl_alpha_w: float | np.ndarray,
    cl_alpha_h: float | np.ndarray,
    cl_alpha_v: float | np.ndarray,
    s_h_m2: float | np.ndarray,
    s_v_m2: float | np.ndarray,
    ar_v: float | np.ndarray,
    l_v_m: float | np.ndarray,
    d_eps_d_alpha: float | np.ndarray,
    k_z_m: float | np.ndarray,
    rho_kg_m3: float | np.ndarray,
    v_stall_ms: float | np.ndarray,
    v_cruise_ms: float | np.ndarray,
    v_dive_ms: float | np.ndarray,
    n_lim_pos: float | np.ndarray,
    n_lim_neg: float | np.ndarray,
    sf_ult: float | np.ndarray,
    u_de_vc_ms: float | np.ndarray = 15.24,
    u_de_vd_ms: float | np.ndarray = 7.62,
    tail_type: TailType = "conventional",
) -> dict[str, Any]:
    """ASTM F3116-24 §4.6.3 gust V-n, §4.18.4 H-tail gust, and §4.21.3 V-tail gust."""
    scalar = (
        is_scalar_value(weight_n)
        and is_scalar_value(s_w_m2)
        and is_scalar_value(rho_kg_m3)
        and is_scalar_value(v_cruise_ms)
    )

    w_n = require_positive(weight_n, "weight_n")
    sw = require_positive(s_w_m2, "s_w_m2")
    mac = require_positive(mac_m, "mac_m")
    claw = require_positive(cl_alpha_w, "cl_alpha_w")
    if tail_type == "tailless":
        clah = require_nonneg(cl_alpha_h, "cl_alpha_h")
        clav = require_nonneg(cl_alpha_v, "cl_alpha_v")
        sh = require_nonneg(s_h_m2, "s_h_m2")
        sv = require_nonneg(s_v_m2, "s_v_m2")
        arv = require_positive(ar_v, "ar_v")
        lv = require_nonneg(l_v_m, "l_v_m")
    else:
        clah = require_positive(cl_alpha_h, "cl_alpha_h")
        clav = require_positive(cl_alpha_v, "cl_alpha_v")
        sh = require_positive(s_h_m2, "s_h_m2")
        sv = require_positive(s_v_m2, "s_v_m2")
        arv = require_positive(ar_v, "ar_v")
        lv = require_positive(l_v_m, "l_v_m")
    deps = as_float64(d_eps_d_alpha, "d_eps_d_alpha")
    kz = require_positive(k_z_m, "k_z_m")
    rho = require_positive(rho_kg_m3, "rho_kg_m3")
    vs = require_positive(v_stall_ms, "v_stall_ms")
    vc = require_positive(v_cruise_ms, "v_cruise_ms")
    vd = require_positive(v_dive_ms, "v_dive_ms")
    nlp = require_positive(n_lim_pos, "n_lim_pos")
    nln = as_float64(n_lim_neg, "n_lim_neg")
    sfu = require_positive(sf_ult, "sf_ult")
    u_vc = require_nonneg(u_de_vc_ms, "u_de_vc_ms")
    u_vd = require_nonneg(u_de_vd_ms, "u_de_vd_ms")

    ws = w_n / sw
    mu_g = (2.0 * ws) / (rho * mac * claw * G0_MS2)
    k_g = 0.88 * mu_g / (5.3 + mu_g)

    eas_factor = np.sqrt(rho / RHO_SL_ISA)
    vc_eas = vc * eas_factor
    vd_eas = vd * eas_factor

    dn_vc = 0.5 * RHO_SL_ISA * k_g * u_vc * vc_eas * claw / ws
    dn_vd = 0.5 * RHO_SL_ISA * k_g * u_vd * vd_eas * claw / ws

    n_gust_vc_pos = 1.0 + dn_vc
    n_gust_vc_neg = 1.0 - dn_vc
    n_gust_vd_pos = 1.0 + dn_vd
    n_gust_vd_neg = 1.0 - dn_vd

    n_des_lim_pos = np.maximum(nlp, np.maximum(n_gust_vc_pos, n_gust_vd_pos))
    n_des_lim_neg = np.minimum(nln, np.minimum(n_gust_vc_neg, n_gust_vd_neg))
    n_des_ult_pos = n_des_lim_pos * sfu
    n_des_ult_neg = n_des_lim_neg * sfu

    if tail_type == "tailless":
        delta_l_ht = np.zeros_like(n_gust_vc_pos, dtype=np.float64)
        l_vt = np.zeros_like(n_gust_vc_pos, dtype=np.float64)
        tail_gust_status = "N/A (tailless)"
    else:
        # §4.18.4 Horizontal tail gust increment
        delta_l_ht = 0.5 * RHO_SL_ISA * k_g * u_vc * vc_eas * clah * sh * (1.0 - deps)

        # §4.21.3 Vertical tail gust load
        c_v_bar = np.sqrt(sv / arv)
        mu_gt = (2.0 * w_n / (rho * c_v_bar * G0_MS2 * clav * sv)) * ((kz / lv) ** 2)
        k_gt = 0.88 * mu_gt / (5.3 + mu_gt)
        l_vt = 0.5 * RHO_SL_ISA * k_gt * u_vc * vc_eas * clav * sv
        tail_gust_status = "active"

    warnings = check_equation_bounds("L1_LOADS_ASTM_GUST_VN", {"V_cruise_eas": vc_eas}, subsystem="structures")

    vn_points: list[dict[str, float | str]] = []
    if scalar:
        vs_f = float(vs)
        vc_f = float(vc)
        vd_f = float(vd)
        nlp_f = float(n_des_lim_pos)
        nln_f = float(n_des_lim_neg)
        sfu_f = float(sfu)
        n_vd_neg_f = float(n_gust_vd_neg)
        va_f = vs_f * math.sqrt(nlp_f)
        speeds = [
            ("0", 0.0),
            ("V_s", vs_f),
            ("1.5*V_s", 1.5 * vs_f),
            ("V_cr", vc_f),
            ("V_A", va_f),
            ("V_D", vd_f),
        ]
        # Keep monotonic speed sorting
        speeds.sort(key=lambda item: item[1])
        for lbl, v_pt in speeds:
            if v_pt == 0.0:
                vn_points.append(
                    {
                        "label": lbl,
                        "v_eas_ms": 0.0,
                        "n_limit_pos": 0.0,
                        "n_ult_pos": 0.0,
                        "n_limit_neg": 0.0,
                        "n_ult_neg": 0.0,
                    }
                )
            else:
                stall_ratio_sq = (v_pt / vs_f) ** 2
                n_lp = min(nlp_f, stall_ratio_sq)
                n_up = min(nlp_f * sfu_f, stall_ratio_sq)
                if lbl == "V_D":
                    n_ln = min(0.0, n_vd_neg_f)
                    n_un = n_ln * sfu_f
                else:
                    n_ln = max(nln_f, -0.6 * stall_ratio_sq)
                    n_un = max(nln_f * sfu_f, -0.6 * stall_ratio_sq)
                vn_points.append(
                    {
                        "label": lbl,
                        "v_eas_ms": v_pt * float(eas_factor),
                        "n_limit_pos": n_lp,
                        "n_ult_pos": n_up,
                        "n_limit_neg": n_ln,
                        "n_ult_neg": n_un,
                    }
                )

    return {
        "n_gust_vc_pos": maybe_scalar(n_gust_vc_pos, scalar),
        "n_gust_vc_neg": maybe_scalar(n_gust_vc_neg, scalar),
        "n_gust_vd_pos": maybe_scalar(n_gust_vd_pos, scalar),
        "n_gust_vd_neg": maybe_scalar(n_gust_vd_neg, scalar),
        "n_design_limit_pos": maybe_scalar(n_des_lim_pos, scalar),
        "n_design_ult_pos": maybe_scalar(n_des_ult_pos, scalar),
        "n_design_limit_neg": maybe_scalar(n_des_lim_neg, scalar),
        "n_design_ult_neg": maybe_scalar(n_des_ult_neg, scalar),
        "delta_l_ht_n": maybe_scalar(delta_l_ht, scalar),
        "l_vt_n": maybe_scalar(l_vt, scalar),
        "tail_gust_status": tail_gust_status,
        "vn_points": vn_points,
        "warnings": warnings,
    }


def compute_loads(
    spec: AircraftSpec,
    atm: dict[str, Any],
    geom: dict[str, Any],
    mass_cg: dict[str, float],
    aero: dict[str, Any],
    stab: dict[str, Any],
    fidelity: FidelityLevel = "L1",
) -> dict[str, Any]:
    """High-level loads wrapper combining ASTM F3116-24 V-n gust and Schrenk distribution."""
    w_n = mass_cg["w_act_kg"] * G0_MS2
    v_cr = spec.mission.v_cruise_ms
    v_d = v_cr * spec.mission.v_dive_ratio
    l_v = spec.tail.arm_v_m if spec.tail.arm_v_m is not None else spec.tail.arm_h_m
    k_z = spec.tail.yaw_radius_of_gyration_m if spec.tail.yaw_radius_of_gyration_m is not None else 0.25 * spec.wing.span_m

    gust = compute_astm_gust_vn(
        weight_n=w_n,
        s_w_m2=geom["s_w"],
        mac_m=geom["mac"],
        cl_alpha_w=stab["cl_alpha_w"],
        cl_alpha_h=stab["cl_alpha_h"],
        cl_alpha_v=stab["cl_alpha_v"],
        s_h_m2=geom["s_h"],
        s_v_m2=geom["s_v"],
        ar_v=spec.tail.ar_v,
        l_v_m=l_v,
        d_eps_d_alpha=stab["d_eps_d_alpha"],
        k_z_m=k_z,
        rho_kg_m3=atm["rho"],
        v_stall_ms=aero["v_stall_ms"],
        v_cruise_ms=v_cr,
        v_dive_ms=v_d,
        n_lim_pos=spec.structure.n_lim_pos,
        n_lim_neg=spec.structure.n_lim_neg,
        sf_ult=spec.structure.sf_ult,
        u_de_vc_ms=spec.structure.gust_u_de_vc_ms,
        u_de_vd_ms=spec.structure.gust_u_de_vd_ms,
        tail_type=spec.tail.tail_type,
    )

    n_ult_use = (
        spec.structure.n_lim_pos * spec.structure.sf_ult
        if fidelity == "L0"
        else float(gust["n_design_ult_pos"])
    )
    q_dive = 0.5 * float(atm["rho"]) * (v_d**2)
    r_o = 0.5 * spec.structure.spar_od_m
    r_i = r_o - spec.structure.spar_thickness_m
    i_spar = (math.pi / 4.0) * (r_o**4 - r_i**4)

    if spec.structure.skin_mode == "composite_or_rigid":
        skin_t = spec.rigid_skin.t_skin_m
        dbox_f = spec.rigid_skin.dbox_area_factor
        g_skin_ovr: float | None = spec.rigid_skin.E_skin_pa / (2.0 * (1.0 + spec.rigid_skin.nu_skin))
    else:
        skin_t = spec.cardboard.thickness_m
        dbox_f = spec.cardboard.dbox_area_factor
        g_skin_ovr = None

    schrenk = compute_schrenk_loads(
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        taper_ratio=spec.wing.taper_ratio,
        weight_n=w_n,
        n_ult=n_ult_use,
        m_wing_kg=mass_cg["m_wing_kg"],
        m_batt_kg=mass_cg["m_batt_kg"],
        y_batt_m=spec.wing.y_batt_m,
        cm0=spec.airfoil.cm0,
        q_dive_pa=q_dive,
        s_w_m2=float(geom["s_w"]),
        mac_m=float(geom["mac"]),
        sf_ult=spec.structure.sf_ult,
        e_spar_pa=spec.structure.spar_e_pa,
        i_spar_m4=i_spar,
        skin_thickness_m=skin_t,
        skin_d66_nm=spec.cardboard.d66_nm,
        dbox_area_factor=dbox_f,
        g_skin_eff_override=g_skin_ovr,
        n_int=40,
    )

    warnings = [*gust["warnings"], *schrenk["warnings"]]
    return {
        **gust,
        "schrenk": schrenk,
        "n_ult_applied": n_ult_use,
        "warnings": warnings,
    }
