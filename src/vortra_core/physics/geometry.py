"""Trapezoidal wing/tail geometry, thin-walled tube section properties, and mass/CG."""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np

from vortra_core.exceptions import PhysicsValidationError, PhysicsWarning
from vortra_core.physics.atmosphere import (
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)
from vortra_core.rag.registry import check_equation_bounds
from vortra_core.schema.aircraft import AircraftSpec, TailType


def compute_geometry(
    span_m: float | np.ndarray,
    aspect_ratio: float | np.ndarray,
    taper_ratio: float | np.ndarray,
    ht_ratio: float | np.ndarray,
    tc_ratio: float | np.ndarray,
    eff_mask_m: float | np.ndarray,
    volume_h: float | np.ndarray,
    volume_v: float | np.ndarray,
    arm_h_m: float | np.ndarray,
    arm_v_m: float | np.ndarray | None = None,
    tail_type: TailType = "conventional",
    v_tail_dihedral_deg: float | np.ndarray = 35.0,
    winglet_area_m2: float | np.ndarray = 0.0,
) -> dict[str, Any]:
    """Compute wing, spar-clearance, and empennage reference geometry (scalar or 1D batch)."""
    if tail_type not in ("conventional", "v_tail", "tailless"):
        raise PhysicsValidationError(f"Unsupported tail_type: {tail_type}")

    inputs: list[Any] = [span_m, aspect_ratio, taper_ratio, ht_ratio, tc_ratio, eff_mask_m]
    if tail_type != "tailless":
        inputs.extend([volume_h, volume_v, arm_h_m])
        if arm_v_m is not None:
            inputs.append(arm_v_m)
    if tail_type == "v_tail":
        inputs.append(v_tail_dihedral_deg)
    if tail_type == "tailless":
        inputs.append(winglet_area_m2)
    scalar = all(is_scalar_value(v) for v in inputs)

    b = require_positive(span_m, "span_m")
    ar = require_positive(aspect_ratio, "aspect_ratio")
    lam = require_positive(taper_ratio, "taper_ratio")
    if bool(np.any(lam > 1.0)):
        raise PhysicsValidationError("taper_ratio must be <= 1.0")
    ht = require_positive(ht_ratio, "ht_ratio")
    tc = require_positive(tc_ratio, "tc_ratio")
    mask = require_nonneg(eff_mask_m, "eff_mask_m")
    if bool(np.any(mask >= b)):
        raise PhysicsValidationError("eff_mask_m must be < span_m")

    s_w = (b**2) / ar
    c_r = 2.0 * (b / ar) / (1.0 + lam)
    c_t = lam * c_r
    mac = (2.0 / 3.0) * c_r * (1.0 + lam + lam**2) / (1.0 + lam)
    h_eff_r_mm = ht * tc * c_r * 1000.0
    h_eff_t_mm = ht * tc * c_t * 1000.0
    s_exp_ratio = (s_w - mask * c_r) / s_w

    warnings: list[PhysicsWarning] = []
    if tail_type == "tailless":
        wl_area = require_nonneg(winglet_area_m2, "winglet_area_m2")
        b_shape = np.broadcast_shapes(s_w.shape, wl_area.shape)
        s_h = np.zeros(b_shape, dtype=np.float64)
        s_v = np.broadcast_to(wl_area, b_shape).astype(np.float64, copy=False)
        s_vtail_tot = np.zeros(b_shape, dtype=np.float64)
    else:
        vh = require_positive(volume_h, "volume_h")
        vv = require_positive(volume_v, "volume_v")
        lh = require_positive(arm_h_m, "arm_h_m")
        lv = lh if arm_v_m is None else require_positive(arm_v_m, "arm_v_m")
        if tail_type == "conventional":
            s_h = vh * s_w * mac / lh
            s_v = vv * s_w * b / lv
            s_vtail_tot = np.zeros_like(s_w, dtype=np.float64)
        else:  # "v_tail"
            gamma_deg = as_float64(v_tail_dihedral_deg, "v_tail_dihedral_deg")
            if bool(np.any((gamma_deg <= 0.0) | (gamma_deg >= 85.0))):
                raise PhysicsValidationError(
                    "v_tail_dihedral_deg must satisfy 0 < deg < 85"
                )
            gamma_rad = np.deg2rad(gamma_deg)
            cos2 = np.cos(gamma_rad) ** 2
            sin2 = np.sin(gamma_rad) ** 2
            s_h_req = vh * s_w * mac / lh
            s_v_req = vv * s_w * b / lv
            s_vtail_tot = np.maximum(s_h_req / cos2, s_v_req / sin2)
            s_h = s_vtail_tot * cos2
            s_v = s_vtail_tot * sin2
            warnings.extend(
                check_equation_bounds(
                    "L1_VTAIL_PROJECTION",
                    {"v_tail_dihedral_deg": gamma_deg},
                    subsystem="aerodynamics",
                )
            )

    return {
        "s_w": maybe_scalar(s_w, scalar),
        "c_r": maybe_scalar(c_r, scalar),
        "c_t": maybe_scalar(c_t, scalar),
        "mac": maybe_scalar(mac, scalar),
        "h_eff_r_mm": maybe_scalar(h_eff_r_mm, scalar),
        "h_eff_t_mm": maybe_scalar(h_eff_t_mm, scalar),
        "s_h": maybe_scalar(s_h, scalar),
        "s_v": maybe_scalar(s_v, scalar),
        "s_vtail_tot": maybe_scalar(s_vtail_tot, scalar),
        "s_exp_ratio": maybe_scalar(s_exp_ratio, scalar),
        "warnings": warnings,
    }


def compute_tube_section(
    od_m: float | np.ndarray,
    thickness_m: float | np.ndarray,
) -> dict[str, float | np.ndarray]:
    """Compute cross-sectional area and second moments for a hollow circular tube."""
    scalar = is_scalar_value(od_m) and is_scalar_value(thickness_m)
    od = require_positive(od_m, "od_m")
    t = require_positive(thickness_m, "thickness_m")
    if bool(np.any(od <= 2.0 * t)):
        raise PhysicsValidationError("Tube outer diameter must satisfy OD > 2 * thickness")

    r_o = 0.5 * od
    r_i = r_o - t
    r_mid = 0.5 * (r_o + r_i)
    area = math.pi * (r_o**2 - r_i**2)
    i_xx = (math.pi / 4.0) * (r_o**4 - r_i**4)
    j_polar = 2.0 * i_xx
    return {
        "r_o": maybe_scalar(r_o, scalar),
        "r_i": maybe_scalar(r_i, scalar),
        "r_mid": maybe_scalar(r_mid, scalar),
        "area": maybe_scalar(area, scalar),
        "i_xx": maybe_scalar(i_xx, scalar),
        "j_polar": maybe_scalar(j_polar, scalar),
    }


def compute_wing_mass_kg(
    s_w_m2: float | np.ndarray,
    span_m: float | np.ndarray,
    rib_spacing_m: float | np.ndarray,
    wing_base_mass_kg: float = 0.62,
    wing_ref_area_m2: float = 0.7843,
    wing_ref_rib_pitch_m: float = 0.18,
    wing_rib_increment_kg: float = 0.0075,
) -> float | np.ndarray:
    """Parametric wing skin + rib mass model matching legacy v10 BOM #04."""
    scalar = is_scalar_value(s_w_m2) and is_scalar_value(span_m) and is_scalar_value(rib_spacing_m)
    sw = require_positive(s_w_m2, "s_w_m2")
    b = require_positive(span_m, "span_m")
    b_rib = require_positive(rib_spacing_m, "rib_spacing_m")
    rib_delta = np.maximum(0.0, (b / b_rib) - (b / wing_ref_rib_pitch_m))
    m_wing = wing_base_mass_kg * np.power(sw / wing_ref_area_m2, 0.75) + wing_rib_increment_kg * rib_delta
    return maybe_scalar(m_wing, scalar)


def compute_mass_cg(
    spec: AircraftSpec,
    geom: dict[str, Any],
    caliber: Literal["limit", "bom"] = "limit",
) -> dict[str, float]:
    """Compute component masses, OEW, MTOW_des, W_act, and C1/C3 CG positions."""
    s_w = float(geom["s_w"])
    b = spec.wing.span_m

    if spec.wing.wing_mass_override_kg is not None:
        m_wing = spec.wing.wing_mass_override_kg
    else:
        m_wing = float(
            compute_wing_mass_kg(
                s_w_m2=s_w,
                span_m=b,
                rib_spacing_m=spec.wing.rib_spacing_m,
                wing_base_mass_kg=spec.wing.wing_base_mass_kg,
                wing_ref_area_m2=spec.wing.wing_ref_area_m2,
                wing_ref_rib_pitch_m=spec.wing.wing_ref_rib_pitch_m,
                wing_rib_increment_kg=spec.wing.wing_rib_increment_kg,
            )
        )

    spar_sec = compute_tube_section(spec.structure.spar_od_m, spec.structure.spar_thickness_m)
    m_spar = float(spar_sec["area"]) * b * spec.structure.spar_rho_kg_m3

    boom_sec = compute_tube_section(spec.structure.boom_od_m, spec.structure.boom_thickness_m)
    m_boom_single = (
        float(boom_sec["area"]) * spec.structure.boom_length_m * spec.structure.boom_rho_kg_m3
    )
    boom_mult = (
        0.0
        if spec.tail.tail_type == "tailless"
        else (2.0 if spec.structure.boom_layout == "twin_boom" else 1.0)
    )
    m_boom = boom_mult * m_boom_single

    m_batt = spec.battery.mass_kg

    if spec.bom_items:
        oew_kg = 0.0
        moment_c3_kg_m = 0.0
        payload_kg = 0.0
        moment_pay_kg_m = 0.0
        flap_servo_handled = False

        for item in spec.bom_items:
            if item.formula_rule == "boom" and spec.tail.tail_type == "tailless":
                m_i = 0.0
            elif item.measured_mass_kg is not None:
                m_i = item.measured_mass_kg
            elif item.formula_rule == "wing":
                m_i = m_wing
            elif item.formula_rule == "spar":
                m_i = m_spar
            elif item.formula_rule == "batt":
                m_i = m_batt
            elif item.formula_rule == "gear":
                m_i = spec.gear.mass_kg
            elif item.formula_rule == "boom":
                m_i = m_boom
            elif item.formula_rule == "flap":
                flap_servo_handled = True
                extra_servo_mass = 0.015 * spec.flap.extra_servos
                m_i = (
                    (0.09 + spec.flap.mass_kg + extra_servo_mass)
                    if (spec.flap.mass_kg > 0.0 or spec.flap.extra_servos > 0)
                    else item.est_mass_kg
                )
            elif item.formula_rule == "payload":
                m_i = spec.mission.payload_kg
            else:
                m_i = item.est_mass_kg

            is_payload = item.formula_rule == "payload" or item.category.lower() in {"酬載", "payload"}
            if is_payload:
                payload_kg += m_i
                moment_pay_kg_m += m_i * item.x_arm_m
            else:
                oew_kg += m_i
                moment_c3_kg_m += m_i * item.x_arm_m

        if not flap_servo_handled and spec.flap.extra_servos > 0:
            extra_servo_mass = 0.015 * spec.flap.extra_servos
            oew_kg += extra_servo_mass
            moment_c3_kg_m += extra_servo_mass * spec.wing.x_spar_m

        if payload_kg == 0.0 and spec.mission.payload_kg > 0.0:
            payload_kg = spec.mission.payload_kg
            moment_pay_kg_m = payload_kg * spec.mission.payload_x_m
    else:
        # Generic synthetic aircraft without explicit BOM table
        base_fixed_kg = 1.475  # representative avionics, propulsion, fuselage, tail, servos
        extra_servo_mass = 0.015 * spec.flap.extra_servos
        oew_kg = (
            m_wing
            + m_spar
            + m_boom
            + m_batt
            + spec.gear.mass_kg
            + spec.flap.mass_kg
            + extra_servo_mass
            + base_fixed_kg
        )
        payload_kg = spec.mission.payload_kg
        cg_default_m = spec.wing.x_spar_m
        moment_c3_kg_m = oew_kg * cg_default_m
        moment_pay_kg_m = payload_kg * spec.mission.payload_x_m

    if oew_kg <= 0.0:
        raise PhysicsValidationError(f"Computed OEW must be > 0, got {oew_kg}")

    mtow_des_kg = oew_kg + payload_kg
    w_act_kg = spec.mission.mtow_limit_kg if caliber == "limit" else mtow_des_kg
    cg_c3_mm = (moment_c3_kg_m / oew_kg) * 1000.0
    cg_c1_mm = ((moment_c3_kg_m + moment_pay_kg_m) / mtow_des_kg) * 1000.0

    return {
        "m_wing_kg": float(m_wing),
        "m_spar_kg": float(m_spar),
        "m_boom_kg": float(m_boom),
        "m_batt_kg": float(m_batt),
        "oew_kg": float(oew_kg),
        "payload_kg": float(payload_kg),
        "mtow_des_kg": float(mtow_des_kg),
        "w_act_kg": float(w_act_kg),
        "cg_c1_mm": float(cg_c1_mm),
        "cg_c3_mm": float(cg_c3_mm),
    }
