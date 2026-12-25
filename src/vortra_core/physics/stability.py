"""Stability derivatives (L0 compatibility + L1 Gap 4 Raymer Ch.16 / DATCOM)."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

import numpy as np
from scipy.interpolate import PchipInterpolator

from vortra_core.exceptions import PhysicsDomainError, PhysicsValidationError
from vortra_core.physics.atmosphere import (
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)
from vortra_core.rag.registry import check_equation_bounds, load_raymer_fig16_14
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel, TailType


@lru_cache(maxsize=1)
def _raymer_kf_interpolator() -> PchipInterpolator:
    data = load_raymer_fig16_14()
    x = np.asarray(data["x_w_root_qc_over_lf"], dtype=np.float64)
    y = np.asarray(data["kf_per_rad"], dtype=np.float64)
    return PchipInterpolator(x, y, extrapolate=True)


def raymer_kf_pchip(x_over_lf: float | np.ndarray) -> float | np.ndarray:
    """Evaluate Raymer (1989) Fig. 16.14 fuselage pitching factor k_f (rad^-1) via PCHIP."""
    scalar = is_scalar_value(x_over_lf)
    x = as_float64(x_over_lf, "x_w_root_qc_over_lf")
    kf = np.asarray(_raymer_kf_interpolator()(x), dtype=np.float64)
    return maybe_scalar(kf, scalar)


def compute_stability_batch(
    *,
    span_m: float | np.ndarray,
    aspect_ratio: float | np.ndarray,
    taper_ratio: float | np.ndarray,
    sweep_qc_deg: float | np.ndarray,
    s_w_m2: float | np.ndarray,
    mac_m: float | np.ndarray,
    s_exp_ratio: float | np.ndarray,
    s_v_m2: float | np.ndarray,
    x_spar_m: float | np.ndarray,
    cg_c1_m: float | np.ndarray,
    cg_c3_m: float | np.ndarray,
    eta_af: float | np.ndarray,
    fus_w_m: float | np.ndarray,
    fus_h_m: float | np.ndarray,
    fus_l_m: float | np.ndarray,
    fus_k_taper_side: float | np.ndarray,
    x_w_root_qc_m: float | np.ndarray,
    z_w_m: float | np.ndarray,
    volume_h: float | np.ndarray,
    volume_v: float | np.ndarray,
    arm_h_m: float | np.ndarray,
    ar_h: float | np.ndarray,
    ar_v: float | np.ndarray,
    eta_h: float | np.ndarray,
    eta_af_t: float | np.ndarray,
    mach: float | np.ndarray = 0.058,
    fidelity: FidelityLevel = "L1",
    s_h_m2: float | np.ndarray | None = None,
    arm_v_m: float | np.ndarray | None = None,
    tail_type: TailType = "conventional",
) -> dict[str, Any]:
    """Compute longitudinal and directional static/dynamic stability derivatives."""
    if tail_type not in ("conventional", "v_tail", "tailless"):
        raise PhysicsValidationError(f"Unsupported tail_type: {tail_type}")

    scalar = (
        is_scalar_value(span_m)
        and is_scalar_value(aspect_ratio)
        and is_scalar_value(cg_c1_m)
        and is_scalar_value(mach)
        and is_scalar_value(volume_h)
        and is_scalar_value(s_v_m2)
        and (s_h_m2 is None or is_scalar_value(s_h_m2))
        and (arm_v_m is None or is_scalar_value(arm_v_m))
    )

    b = require_positive(span_m, "span_m")
    ar = require_positive(aspect_ratio, "aspect_ratio")
    lam = require_positive(taper_ratio, "taper_ratio")
    sweep_deg = as_float64(sweep_qc_deg, "sweep_qc_deg")
    sw = require_positive(s_w_m2, "s_w_m2")
    mac = require_positive(mac_m, "mac_m")
    sexp = require_positive(s_exp_ratio, "s_exp_ratio")
    xspar = as_float64(x_spar_m, "x_spar_m")
    cg1 = as_float64(cg_c1_m, "cg_c1_m")
    cg3 = as_float64(cg_c3_m, "cg_c3_m")
    eaf = require_positive(eta_af, "eta_af")
    wf = require_positive(fus_w_m, "fuselage.width_m")
    hf = require_positive(fus_h_m, "fuselage.height_m")
    lf = require_positive(fus_l_m, "fuselage.length_m")
    kts = require_positive(fus_k_taper_side, "fuselage.k_taper_side")
    xw_qc = require_nonneg(x_w_root_qc_m, "x_w_root_qc_m")
    zw = as_float64(z_w_m, "z_w_m")

    if tail_type == "tailless":
        sv = require_nonneg(s_v_m2, "s_v_m2")
        vh = require_nonneg(volume_h, "volume_h")
        vv = require_nonneg(volume_v, "volume_v")
        lh = require_nonneg(arm_h_m, "arm_h_m")
        lv = lh if arm_v_m is None else require_nonneg(arm_v_m, "arm_v_m")
        sh = np.zeros_like(sw, dtype=np.float64) if s_h_m2 is None else require_nonneg(s_h_m2, "s_h_m2")
        arh = require_nonneg(ar_h, "ar_h")
        arv = require_nonneg(ar_v, "ar_v")
        eh = require_nonneg(eta_h, "eta_h")
        eaft = require_nonneg(eta_af_t, "eta_af_t")
        if bool(np.any((sv > 0.0) & (eaft <= 0.0))):
            raise PhysicsValidationError("eta_af_t must be > 0 when winglet area s_v_m2 > 0")
    else:
        sv = require_positive(s_v_m2, "s_v_m2")
        vh = require_positive(volume_h, "volume_h")
        vv = require_positive(volume_v, "volume_v")
        lh = require_positive(arm_h_m, "arm_h_m")
        lv = lh if arm_v_m is None else require_positive(arm_v_m, "arm_v_m")
        sh = (vh * sw * mac / lh) if s_h_m2 is None else require_positive(s_h_m2, "s_h_m2")
        arh = require_positive(ar_h, "ar_h")
        arv = require_positive(ar_v, "ar_v")
        eh = require_positive(eta_h, "eta_h")
        eaft = require_positive(eta_af_t, "eta_af_t")

    m_num = require_nonneg(mach, "mach")

    if bool(np.any(m_num >= 1.0)):
        raise PhysicsDomainError("Subsonic stability derivatives require Mach < 1.0")

    warnings = []
    if tail_type == "tailless":
        if fidelity == "L0":
            cl_alpha_w = 2.0 * math.pi * eaf * ar / (2.0 + np.sqrt(4.0 + ar**2))
            cl_alpha_h = np.zeros_like(cl_alpha_w, dtype=np.float64)
            cl_alpha_v_raw = 2.0 * math.pi * arv / (2.0 + np.sqrt(4.0 + arv**2))
            cl_alpha_v = np.where(sv > 0.0, cl_alpha_v_raw, 0.0)
            d_eps_da = np.zeros_like(cl_alpha_w, dtype=np.float64)
            delta_xnp_fus = np.full_like(cl_alpha_w, -0.05)
            x_np_mac = 0.25 + delta_xnp_fus
            c_mq = -0.7 * cl_alpha_w * ((ar + 2.0) / (ar + 4.0))
            l_wl = 0.5 * b * np.abs(np.tan(np.deg2rad(sweep_deg))) + 0.25 * mac
            vv_wl = (sv * l_wl) / (sw * b)
            c_n_beta = np.where(sv > 0.0, vv_wl * 0.92 * cl_alpha_v, 0.0) - 0.018
        else:
            beta = np.sqrt(1.0 - m_num**2)
            lam_c4 = np.deg2rad(sweep_deg)
            tan_lam_c2 = np.tan(lam_c4) - ((1.0 - lam) / (ar * (1.0 + lam)))

            cl_alpha_w = (
                (2.0 * math.pi * ar)
                / (
                    2.0
                    + np.sqrt(
                        4.0
                        + ((ar**2) * (beta**2) / (eaf**2)) * (1.0 + (tan_lam_c2**2) / (beta**2))
                    )
                )
                * sexp
            )
            cl_alpha_h = np.zeros_like(cl_alpha_w, dtype=np.float64)
            eaft_safe = np.where(eaft > 0.0, eaft, 1.0)
            cl_alpha_v_raw = (2.0 * math.pi * arv) / (
                2.0 + np.sqrt(4.0 + ((arv**2) * (beta**2) / (eaft_safe**2)))
            )
            cl_alpha_v = np.where(sv > 0.0, cl_alpha_v_raw, 0.0)
            d_eps_da = np.zeros_like(cl_alpha_w, dtype=np.float64)

            x_ratio = xw_qc / lf
            kf = as_float64(raymer_kf_pchip(x_ratio), "kf")
            delta_xnp_fus = -(kf * (wf**2) * lf) / (sw * mac * cl_alpha_w)
            x_np_mac = 0.25 + delta_xnp_fus
            c_mq = -0.7 * cl_alpha_w * ((ar + 2.0) / (ar + 4.0)) - 0.1 * cl_alpha_w * (np.tan(lam_c4) ** 2)

            eta_v_sigma = (
                0.724
                + 3.06 * ((sv / sw) / (1.0 + np.cos(lam_c4)))
                + 0.4 * (zw / hf)
                + 0.009 * ar
            )
            l_wl = 0.5 * b * np.abs(np.tan(lam_c4)) + 0.25 * mac
            vv_wl = (sv * l_wl) / (sw * b)
            s_side_f = hf * lf * kts
            k_n = 0.086
            k_rl = 1.20
            c_n_beta = (
                np.where(sv > 0.0, vv_wl * cl_alpha_v * eta_v_sigma, 0.0)
                + 0.04 * (np.sin(lam_c4) ** 2)
                - k_n * k_rl * (s_side_f * lf) / (sw * b)
            )

            warnings.extend(
                check_equation_bounds(
                    "L1_STAB_DERIVATIVES",
                    {"x_w_root_qc_over_lf": x_ratio, "mach": m_num, "aspect_ratio": ar},
                    subsystem="stability",
                )
            )
            warnings.extend(
                check_equation_bounds(
                    "L1_TAILLESS_STAB",
                    {"sweep_qc_deg": sweep_deg},
                    subsystem="stability",
                )
            )
    else:
        vh_use = vh if tail_type == "conventional" else (sh * lh) / (sw * mac)
        vv_use = vv if tail_type == "conventional" else (sv * lv) / (sw * b)

        if fidelity == "L0":
            cl_alpha_w = 2.0 * math.pi * eaf * ar / (2.0 + np.sqrt(4.0 + ar**2))
            cl_alpha_h = 2.0 * math.pi * eaft * arh / (2.0 + np.sqrt(4.0 + arh**2))
            cl_alpha_v = 2.0 * math.pi * arv / (2.0 + np.sqrt(4.0 + arv**2))
            d_eps_da = np.full_like(cl_alpha_w, 0.35)
            delta_xnp_fus = np.full_like(cl_alpha_w, -0.05)
            x_np_mac = (
                0.25
                + vh_use
                * eh
                * ((eaft * arh / (2.0 + np.sqrt(4.0 + arh**2))) / (eaf * ar / (2.0 + np.sqrt(4.0 + ar**2))))
                * (1.0 - 0.35)
                - 0.05
            )
            c_n_beta = vv_use * 0.92 * cl_alpha_v - 0.018
            c_mq = np.full_like(cl_alpha_w, -12.0)
        else:
            beta = np.sqrt(1.0 - m_num**2)
            lam_c4 = np.deg2rad(sweep_deg)
            tan_lam_c2 = np.tan(lam_c4) - ((1.0 - lam) / (ar * (1.0 + lam)))

            cl_alpha_w = (
                (2.0 * math.pi * ar)
                / (
                    2.0
                    + np.sqrt(
                        4.0
                        + ((ar**2) * (beta**2) / (eaf**2)) * (1.0 + (tan_lam_c2**2) / (beta**2))
                    )
                )
                * sexp
            )
            cl_alpha_h = (2.0 * math.pi * arh) / (
                2.0 + np.sqrt(4.0 + ((arh**2) * (beta**2) / (eaft**2)))
            )
            cl_alpha_v = (2.0 * math.pi * arv) / (
                2.0 + np.sqrt(4.0 + ((arv**2) * (beta**2) / (eaft**2)))
            )
            d_eps_da = 2.0 * cl_alpha_w / (math.pi * ar)

            x_ratio = xw_qc / lf
            kf = as_float64(raymer_kf_pchip(x_ratio), "kf")
            delta_xnp_fus = -(kf * (wf**2) * lf) / (sw * mac * cl_alpha_w)
            x_np_mac = 0.25 + eh * vh_use * (cl_alpha_h / cl_alpha_w) * (1.0 - d_eps_da) + delta_xnp_fus

            eta_v_sigma = (
                0.724
                + 3.06 * ((sv / sw) / (1.0 + np.cos(lam_c4)))
                + 0.4 * (zw / hf)
                + 0.009 * ar
            )
            s_side_f = hf * lf * kts
            k_n = 0.086  # 0.0015 deg^-1 * 180/pi
            k_rl = 1.20
            c_n_beta = vv_use * cl_alpha_v * eta_v_sigma - k_n * k_rl * (s_side_f * lf) / (sw * b)
            c_mq = -2.0 * eh * vh_use * cl_alpha_h * (lh / mac) * 1.10

            warnings.extend(
                check_equation_bounds(
                    "L1_STAB_DERIVATIVES",
                    {"x_w_root_qc_over_lf": x_ratio, "mach": m_num, "aspect_ratio": ar},
                    subsystem="stability",
                )
            )

    sm_c1 = x_np_mac - ((cg1 - (xspar - 0.30 * mac)) / mac)
    sm_c3 = x_np_mac - ((cg3 - (xspar - 0.30 * mac)) / mac)

    return {
        "cl_alpha_w": maybe_scalar(cl_alpha_w, scalar),
        "cl_alpha_h": maybe_scalar(cl_alpha_h, scalar),
        "cl_alpha_v": maybe_scalar(cl_alpha_v, scalar),
        "d_eps_d_alpha": maybe_scalar(d_eps_da, scalar),
        "delta_xnp_fus": maybe_scalar(delta_xnp_fus, scalar),
        "x_np_mac": maybe_scalar(x_np_mac, scalar),
        "sm_c1": maybe_scalar(sm_c1, scalar),
        "sm_c3": maybe_scalar(sm_c3, scalar),
        "c_n_beta": maybe_scalar(c_n_beta, scalar),
        "c_mq": maybe_scalar(c_mq, scalar),
        "warnings": warnings,
    }


def compute_stability(
    spec: AircraftSpec,
    atm: dict[str, Any],
    geom: dict[str, Any],
    mass_cg: dict[str, float],
    fidelity: FidelityLevel = "L1",
) -> dict[str, Any]:
    """High-level stability wrapper for AircraftSpec."""
    c_r = float(geom["c_r"])
    x_w_root_qc = (
        spec.fuselage.x_w_root_qc_m
        if spec.fuselage.x_w_root_qc_m is not None
        else max(0.0, spec.wing.x_spar_m - 0.05 * c_r)
    )
    z_w = (
        spec.fuselage.z_w_m
        if spec.fuselage.z_w_m is not None
        else -0.5 * spec.fuselage.height_m
    )
    mach = float(spec.mission.v_cruise_ms) / float(atm["a"])

    return compute_stability_batch(
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        taper_ratio=spec.wing.taper_ratio,
        sweep_qc_deg=spec.wing.sweep_qc_deg,
        s_w_m2=geom["s_w"],
        mac_m=geom["mac"],
        s_exp_ratio=geom["s_exp_ratio"],
        s_v_m2=geom["s_v"],
        x_spar_m=spec.wing.x_spar_m,
        cg_c1_m=mass_cg["cg_c1_mm"] / 1000.0,
        cg_c3_m=mass_cg["cg_c3_mm"] / 1000.0,
        eta_af=spec.airfoil.eta_af,
        fus_w_m=spec.fuselage.width_m,
        fus_h_m=spec.fuselage.height_m,
        fus_l_m=spec.fuselage.length_m,
        fus_k_taper_side=spec.fuselage.k_taper_side,
        x_w_root_qc_m=x_w_root_qc,
        z_w_m=z_w,
        volume_h=spec.tail.volume_h,
        volume_v=spec.tail.volume_v,
        arm_h_m=spec.tail.arm_h_m,
        ar_h=spec.tail.ar_h,
        ar_v=spec.tail.ar_v,
        eta_h=spec.tail.eta_h,
        eta_af_t=spec.tail.eta_af_t,
        mach=mach,
        fidelity=fidelity,
        s_h_m2=geom["s_h"],
        arm_v_m=spec.tail.arm_v_m,
        tail_type=spec.tail.tail_type,
    )
