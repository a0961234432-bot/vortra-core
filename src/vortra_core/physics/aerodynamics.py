"""Aerodynamics module: L0 compatibility and L1 Gaps 1-3 (trim CLmax, Swet_f, Nita-Scholz)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from vortra_core.exceptions import PhysicsDomainError, PhysicsValidationError, PhysicsWarning
from vortra_core.physics.atmosphere import (
    G0_MS2,
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)
from vortra_core.rag.registry import check_equation_bounds
from vortra_core.schema.aircraft import (
    AircraftSpec,
    BoomLayout,
    FidelityLevel,
    FuselageShape,
    TailType,
)


def compute_fuselage_wetted_area(
    width_m: float | np.ndarray,
    height_m: float | np.ndarray,
    length_m: float | np.ndarray,
    shape: FuselageShape = "box_tapered",
    k_taper: float = 0.885,
) -> dict[str, float | np.ndarray]:
    """Compute equivalent diameter d_f, fineness f, form factor FF_f, and wetted area Swet_f."""
    scalar = is_scalar_value(width_m) and is_scalar_value(height_m) and is_scalar_value(length_m)
    w_f = require_positive(width_m, "fuselage.width_m")
    h_f = require_positive(height_m, "fuselage.height_m")
    l_f = require_positive(length_m, "fuselage.length_m")
    k_t = require_positive(np.asarray(k_taper, dtype=np.float64), "fuselage.k_taper")

    d_f = np.sqrt(4.0 * w_f * h_f / math.pi)
    f = l_f / d_f
    ff_f = 1.0 + 60.0 / (f**3) + f / 400.0

    if shape == "box_tapered":
        swet_f = 2.0 * (w_f + h_f) * l_f * k_t
    elif shape == "cylinder_tapered":
        if bool(np.any(f <= 2.0)):
            raise PhysicsDomainError("Cylinder tapered fuselage requires fineness ratio f > 2.0")
        swet_f = math.pi * d_f * l_f * np.power(1.0 - 2.0 / f, 2.0 / 3.0) * (1.0 + 1.0 / (f**2))
    else:
        raise PhysicsValidationError(f"Unsupported fuselage shape: {shape}")

    return {
        "d_f": maybe_scalar(d_f, scalar),
        "fineness_f": maybe_scalar(f, scalar),
        "ff_f": maybe_scalar(ff_f, scalar),
        "swet_f": maybe_scalar(swet_f, scalar),
    }


def compute_oswald_nita_scholz(
    aspect_ratio: float | np.ndarray,
    taper_ratio: float | np.ndarray,
    sweep_qc_deg: float | np.ndarray,
    df_over_b: float | np.ndarray,
    mach: float | np.ndarray,
    cd0: float | np.ndarray,
) -> dict[str, Any]:
    """Nita & Scholz (2012) DLRK Eq. 35-42 Oswald span efficiency factor."""
    inputs = [aspect_ratio, taper_ratio, sweep_qc_deg, df_over_b, mach, cd0]
    scalar = all(is_scalar_value(v) for v in inputs)

    ar = require_positive(aspect_ratio, "aspect_ratio")
    lam = require_positive(taper_ratio, "taper_ratio")
    sweep = as_float64(sweep_qc_deg, "sweep_qc_deg")
    df_b = require_nonneg(df_over_b, "df_over_b")
    m = require_nonneg(mach, "mach")
    c_d0 = require_nonneg(cd0, "cd0")

    if bool(np.any(df_b >= 0.707)):
        raise PhysicsDomainError("df_over_b must be < 1/sqrt(2) for positive k_e,F")

    lam_opt = 0.45 * np.exp(-0.0375 * np.abs(sweep))
    d_lam = -0.357 + lam_opt
    u = lam - d_lam
    f_u = 0.0524 * (u**4) - 0.15 * (u**3) + 0.1659 * (u**2) - 0.0706 * u + 0.0119
    e_theo = 1.0 / (1.0 + f_u * ar)
    k_ef = 1.0 - 2.0 * (df_b**2)

    m_excess = np.maximum(0.0, m / 0.3 - 1.0)
    k_em = np.where(m <= 0.3, 1.0, -0.001521 * np.power(m_excess, 10.82) + 1.0)
    if bool(np.any(k_em <= 0.0)):
        raise PhysicsDomainError("Compressibility Oswald factor k_e,M became non-positive")

    q_inv = 1.0 / (e_theo * k_ef)
    p_visc = 0.38 * c_d0
    e = k_em / (q_inv + p_visc * math.pi * ar)

    warnings = check_equation_bounds(
        "L1_AERO_OSWALD_NITA_SCHOLZ",
        {
            "aspect_ratio": ar,
            "taper_ratio": lam,
            "df_over_b": df_b,
            "mach": m,
        },
        subsystem="aerodynamics",
    )
    return {
        "e": maybe_scalar(e, scalar),
        "e_theo": maybe_scalar(e_theo, scalar),
        "k_ef": maybe_scalar(k_ef, scalar),
        "k_em": maybe_scalar(k_em, scalar),
        "warnings": warnings,
    }


def compute_cl_max_eff(
    cl_max_2d: float | np.ndarray,
    s_exp_ratio: float | np.ndarray,
    f_rough: float | np.ndarray,
    dcl_flap: float | np.ndarray,
    sweep_qc_deg: float | np.ndarray,
    cm0: float | np.ndarray,
    mac_m: float | np.ndarray,
    l_h_m: float | np.ndarray | None,
    cg_m: float | np.ndarray,
    x_spar_m: float | np.ndarray,
    fidelity: FidelityLevel = "L1",
    re_stall: float | np.ndarray | None = None,
    tail_type: TailType = "conventional",
) -> dict[str, Any]:
    """Compute effective 3D CLmax with L0 flat 0.95 factor or L1 tail trim download."""
    if tail_type not in ("conventional", "v_tail", "tailless"):
        raise PhysicsValidationError(f"Unsupported tail_type: {tail_type}")

    inputs: list[Any] = [cl_max_2d, s_exp_ratio, f_rough, dcl_flap, sweep_qc_deg, cm0, mac_m, cg_m, x_spar_m]
    if tail_type != "tailless" and l_h_m is not None:
        inputs.append(l_h_m)
    scalar = all(is_scalar_value(v) for v in inputs)

    cl2d = require_positive(cl_max_2d, "cl_max_2d")
    sexp = require_positive(s_exp_ratio, "s_exp_ratio")
    fr = require_positive(f_rough, "f_rough")
    dcl_f = require_nonneg(dcl_flap, "dcl_flap")
    sweep = as_float64(sweep_qc_deg, "sweep_qc_deg")
    cm = as_float64(cm0, "cm0")
    mac = require_positive(mac_m, "mac_m")
    cg = as_float64(cg_m, "cg_m")
    xspar = as_float64(x_spar_m, "x_spar_m")

    warnings: list[PhysicsWarning] = []
    if tail_type == "tailless":
        if fidelity == "L0":
            cl_max_eff = 0.9 * cl2d * sexp * fr + dcl_f
        else:
            cl_max_eff = 0.9 * cl2d * np.cos(np.deg2rad(sweep)) * sexp * fr + dcl_f
            bound_vals: dict[str, float | np.ndarray] = {"sweep_qc_deg": sweep}
            if re_stall is not None:
                bound_vals["reynolds"] = as_float64(re_stall, "re_stall")
            warnings.extend(check_equation_bounds("L1_AERO_TRIM_CLMAX", bound_vals, subsystem="aerodynamics"))
        delta_cl_trim = np.zeros_like(cl_max_eff, dtype=np.float64)
        if bool(np.any(cm < 0.0)):
            warnings.append(
                PhysicsWarning(
                    code="TAILLESS_REFLEX_WARN",
                    subsystem="aerodynamics",
                    parameter="cm0",
                    value=float(np.min(cm)),
                    message="Tailless configuration with cm0 < 0 requires reflex airfoil camber or elevon trim drag.",
                )
            )
    else:
        if l_h_m is None:
            raise PhysicsValidationError("l_h_m must be provided when tail_type != 'tailless'")
        lh = require_positive(l_h_m, "l_h_m")
        if fidelity == "L0":
            cl_base = 0.9 * cl2d * sexp * fr
            delta_cl_trim = -0.05 * cl_base
            cl_max_eff = cl_base * 0.95 + dcl_f
        else:
            cl_w_max = 0.9 * cl2d * np.cos(np.deg2rad(sweep)) * sexp * fr + dcl_f
            x_cg_mac = (cg - (xspar - 0.30 * mac)) / mac
            x_ac_wb_mac = 0.25
            delta_cl_trim = cm * (mac / lh) + cl_w_max * ((x_cg_mac - x_ac_wb_mac) * mac / lh)
            cl_max_eff = cl_w_max + delta_cl_trim
            bound_vals = {"sweep_qc_deg": sweep}
            if re_stall is not None:
                bound_vals["reynolds"] = as_float64(re_stall, "re_stall")
            warnings.extend(check_equation_bounds("L1_AERO_TRIM_CLMAX", bound_vals, subsystem="aerodynamics"))

    if bool(np.any(cl_max_eff <= 0.0)):
        raise PhysicsDomainError("Effective CL_max_eff must remain > 0")

    return {
        "cl_max_eff": maybe_scalar(cl_max_eff, scalar),
        "delta_cl_trim": maybe_scalar(delta_cl_trim, scalar),
        "warnings": warnings,
    }


def compute_aerodynamics_batch(
    *,
    w_act_kg: float | np.ndarray,
    mtow_des_kg: float | np.ndarray,
    cg_c1_m: float | np.ndarray,
    span_m: float | np.ndarray,
    aspect_ratio: float | np.ndarray,
    taper_ratio: float | np.ndarray,
    sweep_qc_deg: float | np.ndarray,
    s_w_m2: float | np.ndarray,
    c_r_m: float | np.ndarray,
    mac_m: float | np.ndarray,
    s_h_m2: float | np.ndarray,
    s_v_m2: float | np.ndarray,
    s_exp_ratio: float | np.ndarray,
    eff_mask_m: float | np.ndarray,
    x_spar_m: float | np.ndarray,
    tc_ratio: float | np.ndarray,
    max_tc_xc: float | np.ndarray,
    cl_max_2d: float | np.ndarray,
    cm0: float | np.ndarray,
    f_rough: float | np.ndarray,
    dcl_flap: float | np.ndarray,
    flap_dcd0: float | np.ndarray,
    fus_w_m: float | np.ndarray,
    fus_h_m: float | np.ndarray,
    fus_l_m: float | np.ndarray,
    fus_shape: FuselageShape,
    fus_k_taper: float,
    fus_swet_l0_m2: float,
    cd_misc: float | np.ndarray,
    tail_cd: float | np.ndarray,
    l_h_m: float | np.ndarray | None,
    gear_dq_m2: float | np.ndarray,
    v_cruise_ms: float | np.ndarray,
    v_stall_req_ms: float | np.ndarray,
    rho_kg_m3: float | np.ndarray,
    rho_35c_kg_m3: float | np.ndarray,
    mu_pa_s: float | np.ndarray,
    a_ms: float | np.ndarray,
    fidelity: FidelityLevel = "L1",
    l2_cl_cd_override: tuple[np.ndarray, np.ndarray] | None = None,
    tail_type: TailType = "conventional",
    s_vtail_tot_m2: float | np.ndarray | None = None,
    boom_layout: BoomLayout = "single_boom",
    boom_od_m: float | np.ndarray | None = None,
    boom_length_m: float | np.ndarray | None = None,
) -> dict[str, Any]:
    """Vectorized aerodynamics kernel supporting scalar and (N,) float64 inputs."""
    if tail_type not in ("conventional", "v_tail", "tailless"):
        raise PhysicsValidationError(f"Unsupported tail_type: {tail_type}")
    if boom_layout not in ("single_boom", "twin_boom"):
        raise PhysicsValidationError(f"Unsupported boom_layout: {boom_layout}")

    scalar = (
        is_scalar_value(w_act_kg)
        and is_scalar_value(rho_kg_m3)
        and is_scalar_value(v_cruise_ms)
        and is_scalar_value(f_rough)
        and is_scalar_value(span_m)
        and is_scalar_value(aspect_ratio)
        and is_scalar_value(s_w_m2)
        and (s_vtail_tot_m2 is None or is_scalar_value(s_vtail_tot_m2))
        and (boom_od_m is None or is_scalar_value(boom_od_m))
        and (boom_length_m is None or is_scalar_value(boom_length_m))
    )

    w_act = require_positive(w_act_kg, "w_act_kg")
    w_des = require_positive(mtow_des_kg, "mtow_des_kg")
    b = require_positive(span_m, "span_m")
    ar = require_positive(aspect_ratio, "aspect_ratio")
    lam = require_positive(taper_ratio, "taper_ratio")
    sw = require_positive(s_w_m2, "s_w_m2")
    cr = require_positive(c_r_m, "c_r_m")
    mac = require_positive(mac_m, "mac_m")
    if tail_type == "tailless":
        sh = require_nonneg(s_h_m2, "s_h_m2")
        sv = require_nonneg(s_v_m2, "s_v_m2")
    else:
        sh = require_positive(s_h_m2, "s_h_m2")
        sv = require_positive(s_v_m2, "s_v_m2")
    sexp = require_positive(s_exp_ratio, "s_exp_ratio")
    mask = require_nonneg(eff_mask_m, "eff_mask_m")
    tc = require_positive(tc_ratio, "tc_ratio")
    xcm = require_positive(max_tc_xc, "max_tc_xc")
    v_cr = require_positive(v_cruise_ms, "v_cruise_ms")
    v_st_req = require_positive(v_stall_req_ms, "v_stall_req_ms")
    rho = require_positive(rho_kg_m3, "rho_kg_m3")
    rho35 = require_positive(rho_35c_kg_m3, "rho_35c_kg_m3")
    mu = require_positive(mu_pa_s, "mu_pa_s")
    a = require_positive(a_ms, "a_ms")

    re_cruise = rho * v_cr * mac / mu
    re_stall = rho * v_st_req * mac / mu

    warnings = []
    clm = compute_cl_max_eff(
        cl_max_2d=cl_max_2d,
        s_exp_ratio=sexp,
        f_rough=f_rough,
        dcl_flap=dcl_flap,
        sweep_qc_deg=sweep_qc_deg,
        cm0=cm0,
        mac_m=mac,
        l_h_m=l_h_m,
        cg_m=cg_c1_m,
        x_spar_m=x_spar_m,
        fidelity=fidelity,
        re_stall=re_stall,
        tail_type=tail_type,
    )
    cl_max_eff = as_float64(clm["cl_max_eff"], "cl_max_eff")
    delta_cl_trim = as_float64(clm["delta_cl_trim"], "delta_cl_trim")
    warnings.extend(clm["warnings"])

    v_stall = np.sqrt(2.0 * w_act * G0_MS2 / (rho * sw * cl_max_eff))
    v_stall_des = np.sqrt(2.0 * w_des * G0_MS2 / (rho * sw * cl_max_eff))
    v_stall_s2 = np.sqrt(2.0 * w_act * G0_MS2 / (rho35 * sw * cl_max_eff * 0.95))
    v_lof = 1.15 * v_stall

    cf_w = 0.455 / np.power(np.log10(np.maximum(re_cruise, 10.0)), 2.58)
    ff_w = 1.0 + (0.6 / xcm) * tc + 100.0 * np.power(tc, 4)
    cd0_w = cf_w * ff_w * 1.05 * 2.0 * (sw - mask * cr) * (1.0 + 0.25 * tc) / sw

    l_fus = require_positive(fus_l_m, "fuselage.length_m")
    re_f = rho * v_cr * l_fus / mu
    cf_f = 0.455 / np.power(np.log10(np.maximum(re_f, 10.0)), 2.58)
    fus_geom = compute_fuselage_wetted_area(fus_w_m, fus_h_m, l_fus, shape=fus_shape, k_taper=fus_k_taper)
    d_f = as_float64(fus_geom["d_f"], "d_f")
    fineness_f = as_float64(fus_geom["fineness_f"], "fineness_f")
    ff_f = as_float64(fus_geom["ff_f"], "ff_f")

    if fidelity == "L0":
        swet_f = np.full_like(ff_f, float(fus_swet_l0_m2))
    else:
        swet_f = as_float64(fus_geom["swet_f"], "swet_f")
        warnings.extend(
            check_equation_bounds(
                "L1_AERO_FUSELAGE_DRAG",
                {"fineness_ratio": fineness_f},
                subsystem="aerodynamics",
            )
        )

    cd0_f = cf_f * ff_f * 1.05 * swet_f / sw
    t_cd = require_positive(tail_cd, "tail.cd_t")
    if tail_type == "conventional":
        cd0_t = t_cd * 1.25 * 1.05 * 2.0 * (sh + sv) / sw
    elif tail_type == "v_tail":
        s_v_tot = (
            (sh + sv)
            if s_vtail_tot_m2 is None
            else require_positive(s_vtail_tot_m2, "s_vtail_tot_m2")
        )
        cd0_t = t_cd * 1.25 * 1.05 * (2.04 * s_v_tot) / sw
    else:  # "tailless"
        cd0_t = t_cd * 1.05 * (2.0 * sv) / sw

    cd0_gear_misc = require_nonneg(gear_dq_m2, "gear.dq_m2") / sw + require_nonneg(cd_misc, "cd_misc") + require_nonneg(flap_dcd0, "flap_dcd0")
    cd0_pre_boom = cd0_w + cd0_f + cd0_t + cd0_gear_misc
    if boom_layout == "twin_boom" and tail_type != "tailless":
        if boom_od_m is None or boom_length_m is None:
            raise PhysicsValidationError(
                "boom_od_m and boom_length_m must be provided for twin_boom aerodynamic drag"
            )
        b_od = require_positive(boom_od_m, "boom_od_m")
        b_len = require_positive(boom_length_m, "boom_length_m")
        re_boom = rho * v_cr * b_len / mu
        cf_boom = 0.455 / np.power(np.log10(np.maximum(re_boom, 10.0)), 2.58)
        cd0_boom = cf_boom * 1.05 * (2.0 * math.pi * b_od * b_len) / sw
        cd0 = cd0_pre_boom + cd0_boom
        cd0_boom = np.broadcast_to(cd0_boom, cd0.shape)
    else:
        cd0 = cd0_pre_boom
        cd0_boom = np.zeros_like(cd0, dtype=np.float64)

    if fidelity == "L0":
        oswald_e = np.minimum(0.84, np.maximum(0.77, 0.85 - 0.008 * (ar - 5.0)))
    else:
        mach = v_cr / a
        osw = compute_oswald_nita_scholz(
            aspect_ratio=ar,
            taper_ratio=lam,
            sweep_qc_deg=sweep_qc_deg,
            df_over_b=d_f / b,
            mach=mach,
            cd0=cd0,
        )
        oswald_e = as_float64(osw["e"], "oswald_e")
        warnings.extend(osw["warnings"])

    q_cr = 0.5 * rho * (v_cr**2)
    cl_cruise = (w_act * G0_MS2) / (q_cr * sw)

    if l2_cl_cd_override is not None:
        cl_cruise, cd_cruise = l2_cl_cd_override
    else:
        cd_cruise = cd0 + (cl_cruise**2) / (math.pi * ar * oswald_e)

    l_over_d = cl_cruise / cd_cruise
    drag_cruise = q_cr * sw * cd_cruise

    return {
        "re_cruise": maybe_scalar(re_cruise, scalar),
        "re_stall": maybe_scalar(re_stall, scalar),
        "cl_max_eff": maybe_scalar(cl_max_eff, scalar),
        "delta_cl_trim": maybe_scalar(delta_cl_trim, scalar),
        "v_stall_ms": maybe_scalar(v_stall, scalar),
        "v_stall_des_ms": maybe_scalar(v_stall_des, scalar),
        "v_stall_s2_ms": maybe_scalar(v_stall_s2, scalar),
        "v_lof_ms": maybe_scalar(v_lof, scalar),
        "cf_w": maybe_scalar(cf_w, scalar),
        "ff_w": maybe_scalar(ff_w, scalar),
        "cd0_w": maybe_scalar(cd0_w, scalar),
        "swet_f_m2": maybe_scalar(swet_f, scalar),
        "fineness_f": maybe_scalar(fineness_f, scalar),
        "ff_f": maybe_scalar(ff_f, scalar),
        "cd0_f": maybe_scalar(cd0_f, scalar),
        "cd0_t": maybe_scalar(cd0_t, scalar),
        "cd0_gear_misc": maybe_scalar(cd0_gear_misc, scalar),
        "cd0_boom": maybe_scalar(cd0_boom, scalar),
        "cd0": maybe_scalar(cd0, scalar),
        "oswald_e": maybe_scalar(oswald_e, scalar),
        "cl_cruise": maybe_scalar(cl_cruise, scalar),
        "cd_cruise": maybe_scalar(cd_cruise, scalar),
        "l_over_d": maybe_scalar(l_over_d, scalar),
        "drag_cruise_n": maybe_scalar(drag_cruise, scalar),
        "warnings": warnings,
    }


def compute_aerodynamics(
    spec: AircraftSpec,
    atm: dict[str, Any],
    geom: dict[str, Any],
    mass_cg: dict[str, float],
    fidelity: FidelityLevel = "L1",
    l2_cl_cd_override: tuple[np.ndarray, np.ndarray] | None = None,
) -> dict[str, Any]:
    """High-level wrapper evaluating aerodynamics for an AircraftSpec."""
    return compute_aerodynamics_batch(
        w_act_kg=mass_cg["w_act_kg"],
        mtow_des_kg=mass_cg["mtow_des_kg"],
        cg_c1_m=mass_cg["cg_c1_mm"] / 1000.0,
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        taper_ratio=spec.wing.taper_ratio,
        sweep_qc_deg=spec.wing.sweep_qc_deg,
        s_w_m2=geom["s_w"],
        c_r_m=geom["c_r"],
        mac_m=geom["mac"],
        s_h_m2=geom["s_h"],
        s_v_m2=geom["s_v"],
        s_exp_ratio=geom["s_exp_ratio"],
        eff_mask_m=spec.wing.eff_mask_m,
        x_spar_m=spec.wing.x_spar_m,
        tc_ratio=spec.airfoil.thickness_ratio,
        max_tc_xc=spec.airfoil.max_thickness_xc,
        cl_max_2d=spec.airfoil.cl_max_2d,
        cm0=spec.airfoil.cm0,
        f_rough=spec.airfoil.f_rough,
        dcl_flap=spec.flap.delta_cl_max,
        flap_dcd0=spec.flap.delta_cd0,
        fus_w_m=spec.fuselage.width_m,
        fus_h_m=spec.fuselage.height_m,
        fus_l_m=spec.fuselage.length_m,
        fus_shape=spec.fuselage.shape,
        fus_k_taper=spec.fuselage.k_taper,
        fus_swet_l0_m2=spec.fuselage.swet_l0_m2,
        cd_misc=spec.fuselage.cd_misc,
        tail_cd=spec.tail.cd_t,
        l_h_m=spec.tail.arm_h_m,
        gear_dq_m2=spec.gear.dq_m2,
        v_cruise_ms=spec.mission.v_cruise_ms,
        v_stall_req_ms=spec.mission.v_stall_req_ms,
        rho_kg_m3=atm["rho"],
        rho_35c_kg_m3=atm["rho_35c"],
        mu_pa_s=atm["mu"],
        a_ms=atm["a"],
        fidelity=fidelity,
        l2_cl_cd_override=l2_cl_cd_override,
        tail_type=spec.tail.tail_type,
        s_vtail_tot_m2=geom.get("s_vtail_tot") if spec.tail.tail_type == "v_tail" else None,
        boom_layout=spec.structure.boom_layout,
        boom_od_m=spec.structure.boom_od_m,
        boom_length_m=spec.structure.boom_length_m,
    )
