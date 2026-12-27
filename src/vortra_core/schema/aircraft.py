"""Config-as-Code YAML and BOM schemas with strict SI float64 & domain validation."""

from __future__ import annotations

import csv
import json
import math
import re
from numbers import Integral
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vortra_core.exceptions import PhysicsValidationError

FidelityLevel = Literal["L0", "L1", "L2", "L3"]
CaliberMode = Literal["limit", "bom", "both"]
ProvenanceTier = Literal["measured", "simulated", "literature", "assumed", "auto-sized"]
FluteType = Literal["E", "B", "C", "EE", "EB", "BC"]
FuselageShape = Literal["box_tapered", "cylinder_tapered"]
TailType = Literal["conventional", "v_tail", "tailless"]
BoomLayout = Literal["single_boom", "twin_boom"]
SkinMode = Literal["corrugated_cardboard", "composite_or_rigid"]
ConfidenceTier = Literal["經驗公式估算", "數值模擬", "實測", "待實測"]


def _check_finite(value: float, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise PhysicsValidationError(f"{name} must be a real number, got {type(value).__name__}")
    val = float(value)
    if not math.isfinite(val):
        raise PhysicsValidationError(f"{name} must be finite (got {val})")
    return val


def _check_pos(value: float, name: str) -> float:
    val = _check_finite(value, name)
    if val <= 0.0:
        raise PhysicsValidationError(f"{name} must be strictly positive (> 0), got {val}")
    return val


def _check_nonneg(value: float, name: str) -> float:
    val = _check_finite(value, name)
    if val < 0.0:
        raise PhysicsValidationError(f"{name} must be non-negative (>= 0), got {val}")
    return val


class _StrictBase(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class MissionRequirements(_StrictBase):
    v_stall_req_ms: float = 12.0
    v_cruise_ms: float = 20.0
    v_dive_ratio: float = 1.4
    oew_max_kg: float = 4.0
    mtow_limit_kg: float = 8.0
    endurance_req_min: float = 40.0
    roc_target_ms: float = 3.5
    caliber_mode: CaliberMode = "limit"
    payload_kg: float = 3.0
    payload_x_m: float = 0.46
    temperature_c: float = 25.0
    altitude_m: float = 0.0
    relative_humidity_pct: float = 50.0

    @model_validator(mode="after")
    def _validate(self) -> MissionRequirements:
        v_s_req = _check_pos(self.v_stall_req_ms, "mission.v_stall_req_ms")
        v_cr = _check_pos(self.v_cruise_ms, "mission.v_cruise_ms")
        if v_cr <= v_s_req:
            raise PhysicsValidationError(
                f"mission.v_cruise_ms ({v_cr}) must be > mission.v_stall_req_ms ({v_s_req})"
            )
        val_vd = _check_pos(self.v_dive_ratio, "mission.v_dive_ratio")
        if val_vd <= 1.0:
            raise PhysicsValidationError(f"mission.v_dive_ratio must be > 1.0, got {val_vd}")
        oew_max = _check_pos(self.oew_max_kg, "mission.oew_max_kg")
        mtow_lim = _check_pos(self.mtow_limit_kg, "mission.mtow_limit_kg")
        if oew_max > mtow_lim:
            raise PhysicsValidationError(
                f"mission.oew_max_kg ({oew_max}) must be <= mission.mtow_limit_kg ({mtow_lim})"
            )
        _check_pos(self.endurance_req_min, "mission.endurance_req_min")
        _check_nonneg(self.roc_target_ms, "mission.roc_target_ms")
        payload = _check_nonneg(self.payload_kg, "mission.payload_kg")
        if payload >= mtow_lim:
            raise PhysicsValidationError(
                f"mission.payload_kg ({payload}) must be < mission.mtow_limit_kg ({mtow_lim})"
            )
        _check_finite(self.payload_x_m, "mission.payload_x_m")
        t_c = _check_finite(self.temperature_c, "mission.temperature_c")
        if t_c <= -273.15:
            raise PhysicsValidationError(f"mission.temperature_c below absolute zero: {t_c}")
        alt = _check_finite(self.altitude_m, "mission.altitude_m")
        if alt < -500.0:
            raise PhysicsValidationError(f"mission.altitude_m invalid: {alt}")
        rh = _check_finite(self.relative_humidity_pct, "mission.relative_humidity_pct")
        if rh < 0.0 or rh > 100.0:
            raise PhysicsValidationError(
                f"mission.relative_humidity_pct must be in [0, 100], got {rh}"
            )
        return self


class WingSpec(_StrictBase):
    span_m: float
    aspect_ratio: float
    taper_ratio: float = 0.6
    sweep_qc_deg: float = 0.0
    ht_ratio: float = 0.76
    eff_mask_m: float = 0.0
    delta_alpha_nl_deg: float = 2.0
    rib_spacing_m: float = 0.12
    x_spar_m: float = 0.45
    y_batt_m: float = 0.25
    wing_mass_override_kg: float | None = None
    wing_base_mass_kg: float = 0.62
    wing_ref_area_m2: float = 0.7843
    wing_ref_rib_pitch_m: float = 0.18
    wing_rib_increment_kg: float = 0.0075

    @model_validator(mode="after")
    def _validate(self) -> WingSpec:
        b = _check_pos(self.span_m, "wing.span_m")
        _check_pos(self.aspect_ratio, "wing.aspect_ratio")
        lam = _check_pos(self.taper_ratio, "wing.taper_ratio")
        if lam > 1.0:
            raise PhysicsValidationError(f"wing.taper_ratio must be <= 1.0, got {lam}")
        sweep = _check_finite(self.sweep_qc_deg, "wing.sweep_qc_deg")
        if abs(sweep) >= 85.0:
            raise PhysicsValidationError(f"wing.sweep_qc_deg out of range: {sweep}")
        ht = _check_pos(self.ht_ratio, "wing.ht_ratio")
        if ht > 1.0:
            raise PhysicsValidationError(f"wing.ht_ratio must be <= 1.0, got {ht}")
        mask = _check_nonneg(self.eff_mask_m, "wing.eff_mask_m")
        if mask >= b:
            raise PhysicsValidationError(f"wing.eff_mask_m ({mask}) must be < span_m ({b})")
        _check_finite(self.delta_alpha_nl_deg, "wing.delta_alpha_nl_deg")
        _check_pos(self.rib_spacing_m, "wing.rib_spacing_m")
        _check_nonneg(self.x_spar_m, "wing.x_spar_m")
        yb = _check_nonneg(self.y_batt_m, "wing.y_batt_m")
        if yb > 0.5 * b:
            raise PhysicsValidationError(f"wing.y_batt_m ({yb}) exceeds semi-span ({0.5*b})")
        if self.wing_mass_override_kg is not None:
            _check_nonneg(self.wing_mass_override_kg, "wing.wing_mass_override_kg")
        _check_pos(self.wing_base_mass_kg, "wing.wing_base_mass_kg")
        _check_pos(self.wing_ref_area_m2, "wing.wing_ref_area_m2")
        _check_pos(self.wing_ref_rib_pitch_m, "wing.wing_ref_rib_pitch_m")
        _check_nonneg(self.wing_rib_increment_kg, "wing.wing_rib_increment_kg")
        return self


class AirfoilSpec(_StrictBase):
    name: str = "generic_14pct"
    thickness_ratio: float = 0.14
    max_thickness_xc: float = 0.30
    cl_max_2d: float = 1.60
    cm0: float = -0.08
    alpha_0l_deg: float = -3.0
    eta_af: float = 0.95
    f_rough: float = 0.85

    @model_validator(mode="after")
    def _validate(self) -> AirfoilSpec:
        tc = _check_pos(self.thickness_ratio, "airfoil.thickness_ratio")
        if tc >= 1.0:
            raise PhysicsValidationError(f"airfoil.thickness_ratio must be < 1.0, got {tc}")
        xc = _check_pos(self.max_thickness_xc, "airfoil.max_thickness_xc")
        if xc >= 1.0:
            raise PhysicsValidationError(f"airfoil.max_thickness_xc must be < 1.0, got {xc}")
        _check_pos(self.cl_max_2d, "airfoil.cl_max_2d")
        _check_finite(self.cm0, "airfoil.cm0")
        _check_finite(self.alpha_0l_deg, "airfoil.alpha_0l_deg")
        _check_pos(self.eta_af, "airfoil.eta_af")
        fr = _check_pos(self.f_rough, "airfoil.f_rough")
        if fr > 1.0:
            raise PhysicsValidationError(f"airfoil.f_rough must be <= 1.0, got {fr}")
        return self


class FlapSpec(_StrictBase):
    name: str = "none"
    delta_cl_max: float = 0.0
    mass_kg: float = 0.0
    extra_servos: int = 0
    delta_cd0: float = 0.0
    deflection_deg: float = 0.0
    chord_ratio: float = 0.0

    @model_validator(mode="after")
    def _validate(self) -> FlapSpec:
        _check_nonneg(self.delta_cl_max, "flap.delta_cl_max")
        _check_nonneg(self.mass_kg, "flap.mass_kg")
        if self.extra_servos < 0:
            raise PhysicsValidationError("flap.extra_servos must be >= 0")
        _check_nonneg(self.delta_cd0, "flap.delta_cd0")
        _check_finite(self.deflection_deg, "flap.deflection_deg")
        cr = _check_nonneg(self.chord_ratio, "flap.chord_ratio")
        if cr >= 1.0:
            raise PhysicsValidationError(f"flap.chord_ratio must be < 1.0, got {cr}")
        return self


class FuselageSpec(_StrictBase):
    width_m: float = 0.12
    height_m: float = 0.12
    length_m: float = 0.80
    shape: FuselageShape = "box_tapered"
    k_taper: float = 0.885
    k_taper_side: float = 0.85
    swet_l0_m2: float = 0.34
    x_w_root_qc_m: float | None = None
    z_w_m: float | None = None
    cd_misc: float = 0.0025

    @model_validator(mode="after")
    def _validate(self) -> FuselageSpec:
        _check_pos(self.width_m, "fuselage.width_m")
        _check_pos(self.height_m, "fuselage.height_m")
        _check_pos(self.length_m, "fuselage.length_m")
        _check_pos(self.k_taper, "fuselage.k_taper")
        _check_pos(self.k_taper_side, "fuselage.k_taper_side")
        _check_pos(self.swet_l0_m2, "fuselage.swet_l0_m2")
        if self.x_w_root_qc_m is not None:
            _check_nonneg(self.x_w_root_qc_m, "fuselage.x_w_root_qc_m")
        if self.z_w_m is not None:
            _check_finite(self.z_w_m, "fuselage.z_w_m")
        _check_nonneg(self.cd_misc, "fuselage.cd_misc")
        return self


class TailSpec(_StrictBase):
    tail_type: TailType = "conventional"
    v_tail_dihedral_deg: float = 35.0
    winglet_area_m2: float = 0.0
    arm_h_m: float = 0.85
    arm_v_m: float | None = None
    volume_h: float = 0.42
    volume_v: float = 0.05
    ar_h: float = 4.5
    ar_v: float = 1.8
    eta_h: float = 0.90
    airfoil_name: str = "NACA 0009"
    tc_ratio: float = 0.09
    eta_af_t: float = 0.92
    cd_t: float = 0.0068
    yaw_radius_of_gyration_m: float | None = None

    @model_validator(mode="after")
    def _validate(self) -> TailSpec:
        dihedral = _check_finite(self.v_tail_dihedral_deg, "tail.v_tail_dihedral_deg")
        if dihedral <= 0.0 or dihedral >= 85.0:
            raise PhysicsValidationError(
                f"tail.v_tail_dihedral_deg must satisfy 0 < deg < 85, got {dihedral}"
            )
        _check_nonneg(self.winglet_area_m2, "tail.winglet_area_m2")
        _check_pos(self.arm_h_m, "tail.arm_h_m")
        if self.arm_v_m is not None:
            _check_pos(self.arm_v_m, "tail.arm_v_m")
        _check_pos(self.volume_h, "tail.volume_h")
        _check_pos(self.volume_v, "tail.volume_v")
        _check_pos(self.ar_h, "tail.ar_h")
        _check_pos(self.ar_v, "tail.ar_v")
        _check_pos(self.eta_h, "tail.eta_h")
        tc = _check_pos(self.tc_ratio, "tail.tc_ratio")
        if tc >= 1.0:
            raise PhysicsValidationError(f"tail.tc_ratio must be < 1.0, got {tc}")
        _check_pos(self.eta_af_t, "tail.eta_af_t")
        _check_pos(self.cd_t, "tail.cd_t")
        if self.yaw_radius_of_gyration_m is not None:
            _check_pos(self.yaw_radius_of_gyration_m, "tail.yaw_radius_of_gyration_m")
        return self


class GearSpec(_StrictBase):
    name: str = "taildragger_faired"
    dq_m2: float = 0.00211
    mass_kg: float = 0.30
    mu_asphalt: float = 0.04
    mu_grass: float = 0.08
    x_main_m: float = 0.38
    z_cg_m: float = 0.26

    @model_validator(mode="after")
    def _validate(self) -> GearSpec:
        _check_nonneg(self.dq_m2, "gear.dq_m2")
        _check_nonneg(self.mass_kg, "gear.mass_kg")
        _check_nonneg(self.mu_asphalt, "gear.mu_asphalt")
        _check_nonneg(self.mu_grass, "gear.mu_grass")
        _check_nonneg(self.x_main_m, "gear.x_main_m")
        _check_pos(self.z_cg_m, "gear.z_cg_m")
        return self


class PropulsionSpec(_StrictBase):
    """Propulsion parameters (`static_thrust_n` and `thrust_stand_csv` are per-motor caliber)."""

    n_motors: int = 1
    prop_name: str = "generic_16x10"
    diameter_m: float = 0.4064
    pitch_m: float = 0.2540
    eta_p: float = 0.70
    eta_em: float = 0.84
    static_thrust_n: float = 54.0
    rpm_nominal: float = 6500.0
    avionics_power_w: float = 30.0
    servo_stall_power_w: float = 48.0
    go_around_thrust_factor: float = 0.75
    thrust_stand_csv: str | None = None

    @field_validator("n_motors", mode="before")
    @classmethod
    def _validate_n_motors_type(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, Integral):
            raise PhysicsValidationError(
                f"propulsion.n_motors must be an integer, got {type(value).__name__}"
            )
        return int(value)

    @model_validator(mode="after")
    def _validate(self) -> PropulsionSpec:
        if self.n_motors < 1:
            raise PhysicsValidationError(
                f"propulsion.n_motors must be >= 1, got {self.n_motors}"
            )
        _check_pos(self.diameter_m, "propulsion.diameter_m")
        _check_pos(self.pitch_m, "propulsion.pitch_m")
        ep = _check_pos(self.eta_p, "propulsion.eta_p")
        if ep > 1.0:
            raise PhysicsValidationError(f"propulsion.eta_p must be <= 1.0, got {ep}")
        ee = _check_pos(self.eta_em, "propulsion.eta_em")
        if ee > 1.0:
            raise PhysicsValidationError(f"propulsion.eta_em must be <= 1.0, got {ee}")
        _check_pos(self.static_thrust_n, "propulsion.static_thrust_n")
        _check_pos(self.rpm_nominal, "propulsion.rpm_nominal")
        _check_nonneg(self.avionics_power_w, "propulsion.avionics_power_w")
        _check_nonneg(self.servo_stall_power_w, "propulsion.servo_stall_power_w")
        _check_pos(self.go_around_thrust_factor, "propulsion.go_around_thrust_factor")
        return self


class BatterySpec(_StrictBase):
    name: str = "generic_6s2p"
    capacity_ah: float = 10.0
    nominal_voltage_v: float = 21.6
    V_0_v: float | None = None
    k_1_v_per_ah: float | None = None
    V_cutoff_v: float = 18.0
    mass_kg: float = 0.95
    i_max_a: float = 100.0
    dcir_ohm: float = 0.040
    peukert_n: float = 1.05
    peukert_rt_h: float = 1.0
    dod: float = 0.80
    go_around_ocv_v: float = 21.0

    @model_validator(mode="after")
    def _validate(self) -> BatterySpec:
        _check_pos(self.capacity_ah, "battery.capacity_ah")
        v_nom = _check_pos(self.nominal_voltage_v, "battery.nominal_voltage_v")
        v_0: float | None = None
        if self.V_0_v is not None:
            v_0 = _check_pos(self.V_0_v, "battery.V_0_v")
        if self.k_1_v_per_ah is not None:
            _check_nonneg(self.k_1_v_per_ah, "battery.k_1_v_per_ah")
        v_cut = _check_pos(self.V_cutoff_v, "battery.V_cutoff_v")
        if v_cut >= v_nom:
            raise PhysicsValidationError(
                f"battery.V_cutoff_v ({v_cut}) must be < battery.nominal_voltage_v ({v_nom})"
            )
        if v_0 is not None and v_cut >= v_0:
            raise PhysicsValidationError(
                f"battery.V_cutoff_v ({v_cut}) must be < battery.V_0_v ({v_0})"
            )
        _check_pos(self.mass_kg, "battery.mass_kg")
        _check_pos(self.i_max_a, "battery.i_max_a")
        _check_pos(self.dcir_ohm, "battery.dcir_ohm")
        pn = _check_finite(self.peukert_n, "battery.peukert_n")
        if pn < 1.0:
            raise PhysicsValidationError(f"battery.peukert_n must be >= 1.0, got {pn}")
        _check_pos(self.peukert_rt_h, "battery.peukert_rt_h")
        dod = _check_pos(self.dod, "battery.dod")
        if dod > 1.0:
            raise PhysicsValidationError(f"battery.dod must be <= 1.0, got {dod}")
        _check_pos(self.go_around_ocv_v, "battery.go_around_ocv_v")
        return self


class StructureSpec(_StrictBase):
    boom_layout: BoomLayout = "single_boom"
    y_boom_m: float | None = None
    skin_mode: SkinMode = "corrugated_cardboard"

    spar_od_m: float = 0.030
    spar_thickness_m: float = 0.001
    spar_e_pa: float = 65.0e9
    spar_rho_kg_m3: float = 1550.0
    spar_xc_pa: float = 300.0e6
    spar_s_pa: float = 80.0e6
    spar_k_hoop: float = 0.5
    spar_nu12: float = 0.32
    spar_sbear_pa: float = 250.0e6

    boom_od_m: float = 0.028
    boom_thickness_m: float = 0.0015
    boom_length_m: float = 0.70
    boom_g_pa: float = 6.0e9
    boom_e_pa: float = 65.0e9
    boom_sig_pa: float = 300.0e6
    boom_tau_pa: float = 80.0e6
    boom_sbear_pa: float = 250.0e6
    boom_rho_kg_m3: float = 1550.0

    n_lim_pos: float = 3.8
    n_lim_neg: float = -1.52
    sf_ult: float = 1.5
    gust_u_de_vc_ms: float = 15.24
    gust_u_de_vd_ms: float = 7.62

    @model_validator(mode="after")
    def _validate(self) -> StructureSpec:
        if self.y_boom_m is not None:
            _check_pos(self.y_boom_m, "structure.y_boom_m")
        sod = _check_pos(self.spar_od_m, "structure.spar_od_m")
        st = _check_pos(self.spar_thickness_m, "structure.spar_thickness_m")
        if sod <= 2.0 * st:
            raise PhysicsValidationError(
                f"structure.spar_od_m ({sod}) must be > 2 * spar_thickness_m ({2*st})"
            )
        _check_pos(self.spar_e_pa, "structure.spar_e_pa")
        _check_pos(self.spar_rho_kg_m3, "structure.spar_rho_kg_m3")
        _check_pos(self.spar_xc_pa, "structure.spar_xc_pa")
        _check_pos(self.spar_s_pa, "structure.spar_s_pa")
        _check_pos(self.spar_k_hoop, "structure.spar_k_hoop")
        nu = _check_nonneg(self.spar_nu12, "structure.spar_nu12")
        if nu >= 0.5:
            raise PhysicsValidationError(f"structure.spar_nu12 must be < 0.5, got {nu}")
        _check_pos(self.spar_sbear_pa, "structure.spar_sbear_pa")

        bod = _check_pos(self.boom_od_m, "structure.boom_od_m")
        bt = _check_pos(self.boom_thickness_m, "structure.boom_thickness_m")
        if bod <= 2.0 * bt:
            raise PhysicsValidationError(
                f"structure.boom_od_m ({bod}) must be > 2 * boom_thickness_m ({2*bt})"
            )
        _check_pos(self.boom_length_m, "structure.boom_length_m")
        _check_pos(self.boom_g_pa, "structure.boom_g_pa")
        _check_pos(self.boom_e_pa, "structure.boom_e_pa")
        _check_pos(self.boom_sig_pa, "structure.boom_sig_pa")
        _check_pos(self.boom_tau_pa, "structure.boom_tau_pa")
        _check_pos(self.boom_sbear_pa, "structure.boom_sbear_pa")
        _check_pos(self.boom_rho_kg_m3, "structure.boom_rho_kg_m3")

        nlp = _check_pos(self.n_lim_pos, "structure.n_lim_pos")
        if nlp <= 1.0:
            raise PhysicsValidationError(f"structure.n_lim_pos must be > 1.0, got {nlp}")
        nln = _check_finite(self.n_lim_neg, "structure.n_lim_neg")
        if nln >= 0.0:
            raise PhysicsValidationError(f"structure.n_lim_neg must be < 0.0, got {nln}")
        sfu = _check_pos(self.sf_ult, "structure.sf_ult")
        if sfu < 1.0:
            raise PhysicsValidationError(f"structure.sf_ult must be >= 1.0, got {sfu}")
        _check_nonneg(self.gust_u_de_vc_ms, "structure.gust_u_de_vc_ms")
        _check_nonneg(self.gust_u_de_vd_ms, "structure.gust_u_de_vd_ms")
        return self


class RigidSkinSpec(_StrictBase):
    t_skin_m: float = 0.0005
    tau_allow_pa: float = 35.0e6
    E_skin_pa: float = 14.0e9
    nu_skin: float = 0.25
    dbox_area_factor: float = 0.065
    confidence_tier: ConfidenceTier = "待實測"

    @model_validator(mode="after")
    def _validate(self) -> RigidSkinSpec:
        _check_pos(self.t_skin_m, "rigid_skin.t_skin_m")
        _check_pos(self.tau_allow_pa, "rigid_skin.tau_allow_pa")
        _check_pos(self.E_skin_pa, "rigid_skin.E_skin_pa")
        nu = _check_nonneg(self.nu_skin, "rigid_skin.nu_skin")
        if nu >= 0.5:
            raise PhysicsValidationError(f"rigid_skin.nu_skin must be < 0.5, got {nu}")
        _check_pos(self.dbox_area_factor, "rigid_skin.dbox_area_factor")
        return self


class CardboardSpec(_StrictBase):
    flute: FluteType = "B"
    thickness_m: float = 2.85e-3
    d11_nm: float = 3.269
    d22_nm: float = 1.785
    d12_nm: float = 0.7175
    d66_nm: float = 0.6022
    a44_n_per_m: float = 16.81e3
    a55_n_per_m: float = 54.77e3
    ect_n_per_m: float = 5.72e3
    k_hum80_l0: float = 0.90
    k_hum90_l0: float = 0.43
    coating_factor: float = 1.0
    coated_rh80_factor: float = 0.90
    dbox_area_factor: float = 0.065
    seydel_c_s: float = 3.65

    @model_validator(mode="after")
    def _validate(self) -> CardboardSpec:
        _check_pos(self.thickness_m, "cardboard.thickness_m")
        _check_pos(self.d11_nm, "cardboard.d11_nm")
        _check_pos(self.d22_nm, "cardboard.d22_nm")
        _check_pos(self.d12_nm, "cardboard.d12_nm")
        _check_pos(self.d66_nm, "cardboard.d66_nm")
        _check_pos(self.a44_n_per_m, "cardboard.a44_n_per_m")
        _check_pos(self.a55_n_per_m, "cardboard.a55_n_per_m")
        _check_pos(self.ect_n_per_m, "cardboard.ect_n_per_m")
        _check_pos(self.k_hum80_l0, "cardboard.k_hum80_l0")
        _check_pos(self.k_hum90_l0, "cardboard.k_hum90_l0")
        _check_pos(self.coating_factor, "cardboard.coating_factor")
        _check_pos(self.coated_rh80_factor, "cardboard.coated_rh80_factor")
        _check_pos(self.dbox_area_factor, "cardboard.dbox_area_factor")
        _check_pos(self.seydel_c_s, "cardboard.seydel_c_s")
        return self


class JointsSpec(_StrictBase):
    d_pin_m: float = 0.006
    t_joint_m: float | None = None
    e_edge_m: float = 0.018
    w_tab_m: float = 0.036
    n_bolts: int = 2
    n_shear: int = 2
    clearance_ratio: float = 0.02
    cfrp_shear_allow_pa: float = 80.0e6
    cfrp_tens_allow_pa: float = 450.0e6
    cfpetg_uts_xy_pa: float = 58.0e6
    cfpetg_uts_z_pa: float = 28.0e6
    cfpetg_n_lugs: int = 4
    cfpetg_lug_area_m2: float = 96.0e-6
    landing_load_g: float = 6.0
    rail_limit_n: float = 300.0

    @model_validator(mode="after")
    def _validate(self) -> JointsSpec:
        dp = _check_pos(self.d_pin_m, "joints.d_pin_m")
        if self.t_joint_m is not None:
            _check_pos(self.t_joint_m, "joints.t_joint_m")
        _check_pos(self.e_edge_m, "joints.e_edge_m")
        wt = _check_pos(self.w_tab_m, "joints.w_tab_m")
        if wt <= dp:
            raise PhysicsValidationError(f"joints.w_tab_m ({wt}) must be > d_pin_m ({dp})")
        if self.n_bolts < 1:
            raise PhysicsValidationError(f"joints.n_bolts must be >= 1, got {self.n_bolts}")
        if self.n_shear not in (1, 2):
            raise PhysicsValidationError(f"joints.n_shear must be 1 or 2, got {self.n_shear}")
        _check_nonneg(self.clearance_ratio, "joints.clearance_ratio")
        _check_pos(self.cfrp_shear_allow_pa, "joints.cfrp_shear_allow_pa")
        _check_pos(self.cfrp_tens_allow_pa, "joints.cfrp_tens_allow_pa")
        _check_pos(self.cfpetg_uts_xy_pa, "joints.cfpetg_uts_xy_pa")
        _check_pos(self.cfpetg_uts_z_pa, "joints.cfpetg_uts_z_pa")
        if self.cfpetg_n_lugs < 1:
            raise PhysicsValidationError("joints.cfpetg_n_lugs must be >= 1")
        _check_pos(self.cfpetg_lug_area_m2, "joints.cfpetg_lug_area_m2")
        _check_pos(self.landing_load_g, "joints.landing_load_g")
        _check_pos(self.rail_limit_n, "joints.rail_limit_n")
        return self


class BomItem(_StrictBase):
    item_id: str
    category: str
    name: str
    est_mass_kg: float
    measured_mass_kg: float | None = None
    x_arm_m: float
    formula_rule: str = "fixed"
    provenance: ProvenanceTier = "assumed"

    @model_validator(mode="after")
    def _validate(self) -> BomItem:
        _check_nonneg(self.est_mass_kg, f"bom[{self.item_id}].est_mass_kg")
        if self.measured_mass_kg is not None:
            _check_nonneg(self.measured_mass_kg, f"bom[{self.item_id}].measured_mass_kg")
        _check_finite(self.x_arm_m, f"bom[{self.item_id}].x_arm_m")
        return self


class FidelityConfig(_StrictBase):
    aerodynamics: FidelityLevel = "L1"
    stability: FidelityLevel = "L1"
    propulsion: FidelityLevel = "L1"
    structures: FidelityLevel = "L1"
    cardboard: FidelityLevel = "L1"
    joints: FidelityLevel = "L1"
    l2_data_paths: dict[str, str] = Field(default_factory=dict)
    l3_overrides: dict[str, float] = Field(default_factory=dict)
    k_cal_overrides: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate(self) -> FidelityConfig:
        for k, val in self.l3_overrides.items():
            _check_finite(val, f"fidelity.l3_overrides[{k}]")
        for k, val in self.k_cal_overrides.items():
            _check_finite(val, f"fidelity.k_cal_overrides[{k}]")
        return self

    @classmethod
    def uniform(cls, level: FidelityLevel) -> FidelityConfig:
        return cls(
            aerodynamics=level,
            stability=level,
            propulsion=level,
            structures=level,
            cardboard=level,
            joints=level,
        )

    def as_subsystem_dict(self) -> dict[str, FidelityLevel]:
        return {
            "aerodynamics": self.aerodynamics,
            "stability": self.stability,
            "propulsion": self.propulsion,
            "structures": self.structures,
            "cardboard": self.cardboard,
            "joints": self.joints,
        }


_EXT_NS_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")
_EXT_MAX_DEPTH = 8
_EXT_MAX_BYTES = 65536


def _validate_extension_node(node: Any, depth: int, path: str) -> None:
    if depth > _EXT_MAX_DEPTH:
        raise PhysicsValidationError(
            f"{path} exceeds maximum nesting depth of {_EXT_MAX_DEPTH} (got {depth})"
        )
    if node is None or isinstance(node, (bool, str)):
        return
    if isinstance(node, int):
        return
    if isinstance(node, float):
        if not math.isfinite(node):
            raise PhysicsValidationError(f"{path} must be finite (got {node})")
        return
    if isinstance(node, list):
        for idx, item in enumerate(node):
            _validate_extension_node(item, depth + 1, f"{path}[{idx}]")
        return
    if isinstance(node, dict):
        for k, v in node.items():
            if not isinstance(k, str):
                raise PhysicsValidationError(
                    f"{path} dict keys must be str, got {type(k).__name__}"
                )
            _validate_extension_node(v, depth + 1, f"{path}.{k}")
        return
    raise PhysicsValidationError(
        f"{path} has unsupported non-JSON primitive type {type(node).__name__}"
    )


class AircraftSpec(_StrictBase):
    schema_version: Literal["1.1", "1.2"] = "1.2"
    name: str = "generic_uav"
    description: str = ""
    mission: MissionRequirements = Field(default_factory=MissionRequirements)
    wing: WingSpec
    airfoil: AirfoilSpec = Field(default_factory=AirfoilSpec)
    flap: FlapSpec = Field(default_factory=FlapSpec)
    fuselage: FuselageSpec = Field(default_factory=FuselageSpec)
    tail: TailSpec = Field(default_factory=TailSpec)
    gear: GearSpec = Field(default_factory=GearSpec)
    propulsion: PropulsionSpec = Field(default_factory=PropulsionSpec)
    battery: BatterySpec = Field(default_factory=BatterySpec)
    structure: StructureSpec = Field(default_factory=StructureSpec)
    cardboard: CardboardSpec = Field(default_factory=CardboardSpec)
    rigid_skin: RigidSkinSpec = Field(default_factory=RigidSkinSpec)
    joints: JointsSpec = Field(default_factory=JointsSpec)
    bom_items: list[BomItem] = Field(default_factory=list)
    bom_csv: str | None = None
    fidelity: FidelityConfig = Field(default_factory=FidelityConfig)
    provenance: dict[str, ProvenanceTier] = Field(default_factory=dict)
    extensions: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator("extensions", mode="after")
    @classmethod
    def _validate_extensions(
        cls, value: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        for ns, ns_payload in value.items():
            if not (1 <= len(ns) <= 64) or not _EXT_NS_PATTERN.match(ns):
                raise PhysicsValidationError(
                    f"extensions namespace key '{ns}' must match ^[a-z][a-z0-9_-]*$ (len 1..64)"
                )
            _validate_extension_node(ns_payload, depth=1, path=f"extensions.{ns}")
        try:
            encoded = json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise PhysicsValidationError(f"extensions must be JSON-serializable: {exc}") from exc
        if len(encoded) > _EXT_MAX_BYTES:
            raise PhysicsValidationError(
                f"extensions serialized UTF-8 size ({len(encoded)} bytes) exceeds {_EXT_MAX_BYTES} bytes"
            )
        return value

    @model_validator(mode="after")
    def _validate_cross_topology(self) -> AircraftSpec:
        if self.structure.y_boom_m is not None and self.structure.y_boom_m >= 0.5 * self.wing.span_m:
            raise PhysicsValidationError(
                f"structure.y_boom_m ({self.structure.y_boom_m}) must be < 0.5 * wing.span_m "
                f"({0.5 * self.wing.span_m})"
            )
        # tailless + twin_boom is explicitly permitted and handled gracefully as N/A
        return self

    @classmethod
    def from_yaml(cls, path: str | Path) -> AircraftSpec:
        p = Path(path)
        with p.open("r", encoding="utf-8") as fh:
            raw: dict[str, Any] = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise PhysicsValidationError(f"YAML config {p} must be a mapping")
        if "schema_version" not in raw:
            raw = {**raw, "schema_version": "1.1"}
        spec = cls.model_validate(raw)
        if not spec.bom_items and spec.bom_csv:
            csv_path = Path(spec.bom_csv)
            if not csv_path.is_absolute():
                csv_path = p.parent / csv_path
            if csv_path.exists():
                spec = spec.model_copy(update={"bom_items": load_bom_csv(csv_path)})
        return spec

    def to_yaml_dict(self) -> dict[str, Any]:
        """Serialize to JSON-native dict, upgrading schema_version '1.1'->'1.2' when v1.2 features are used."""
        data = self.model_dump(mode="json")
        uses_v12 = (
            bool(self.extensions)
            or any(v == "auto-sized" for v in self.provenance.values())
            or any(it.provenance == "auto-sized" for it in self.bom_items)
        )
        if uses_v12 and data.get("schema_version") == "1.1":
            data["schema_version"] = "1.2"
        return data

    def to_yaml(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = self.to_yaml_dict()
        with p.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(data, fh, sort_keys=False, allow_unicode=True)
        return p


def load_bom_csv(path: str | Path) -> list[BomItem]:
    p = Path(path)
    items: list[BomItem] = []
    with p.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            meas_raw = (row.get("measured_mass_kg") or "").strip()
            meas = float(meas_raw) if meas_raw != "" else None
            x_arm_m = (
                float(row["x_arm_m"])
                if "x_arm_m" in row and row["x_arm_m"] != ""
                else float(row["x_arm_mm"]) / 1000.0
            )
            prov = (row.get("provenance") or ("measured" if meas is not None else "assumed")).strip()
            items.append(
                BomItem(
                    item_id=row["item_id"].strip(),
                    category=row["category"].strip(),
                    name=row["name"].strip(),
                    est_mass_kg=float(row["est_mass_kg"]),
                    measured_mass_kg=meas,
                    x_arm_m=x_arm_m,
                    formula_rule=(row.get("formula_rule") or "fixed").strip(),
                    provenance=prov,  # type: ignore[arg-type]
                )
            )
    return items


def save_bom_csv(items: list[BomItem], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "item_id",
        "category",
        "name",
        "est_mass_kg",
        "measured_mass_kg",
        "x_arm_mm",
        "formula_rule",
        "provenance",
    ]
    with p.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for it in items:
            writer.writerow(
                {
                    "item_id": it.item_id,
                    "category": it.category,
                    "name": it.name,
                    "est_mass_kg": f"{it.est_mass_kg:.10g}",
                    "measured_mass_kg": (
                        "" if it.measured_mass_kg is None else f"{it.measured_mass_kg:.10g}"
                    ),
                    "x_arm_mm": f"{it.x_arm_m * 1000.0:.6f}",
                    "formula_rule": it.formula_rule,
                    "provenance": it.provenance,
                }
            )
    return p
