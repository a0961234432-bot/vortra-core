"""Structured physics solver output schemas (SolveBundle, provenance, Schrenk, V-n)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from vortra_core.exceptions import PhysicsWarning
from vortra_core.schema.aircraft import CaliberMode, FidelityLevel
from vortra_core.schema.redlines import RedlineReport


class _OutBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AtmosphereResult(_OutBase):
    temperature_c: float
    altitude_m: float
    rho_kg_m3: float
    mu_pa_s: float
    a_ms: float
    rho_35c_kg_m3: float


class GeometryResult(_OutBase):
    s_w_m2: float
    c_r_m: float
    c_t_m: float
    mac_m: float
    h_eff_r_mm: float
    h_eff_t_mm: float
    s_h_m2: float
    s_v_m2: float
    s_exp_ratio: float
    s_vtail_tot_m2: float = 0.0


class MassCGResult(_OutBase):
    caliber: Literal["limit", "bom"]
    m_wing_kg: float
    m_spar_kg: float
    m_boom_kg: float
    m_batt_kg: float
    oew_kg: float
    payload_kg: float
    mtow_des_kg: float
    w_act_kg: float
    cg_c1_mm: float
    cg_c3_mm: float


class AerodynamicsResult(_OutBase):
    re_cruise: float
    re_stall: float
    cl_max_eff: float
    delta_cl_trim: float
    v_stall_ms: float
    v_stall_des_ms: float
    v_stall_s2_ms: float
    v_lof_ms: float
    cf_w: float
    ff_w: float
    cd0_w: float
    swet_f_m2: float
    fineness_f: float
    ff_f: float
    cd0_f: float
    cd0_t: float
    cd0_gear_misc: float
    cd0: float
    cd0_boom: float = 0.0
    oswald_e: float
    cl_cruise: float
    cd_cruise: float
    l_over_d: float
    drag_cruise_n: float


class StabilityResult(_OutBase):
    cl_alpha_w: float
    cl_alpha_h: float
    cl_alpha_v: float
    d_eps_d_alpha: float
    delta_xnp_fus: float
    x_np_mac: float
    sm_c1: float
    sm_c3: float
    c_n_beta: float
    c_mq: float


class PropulsionBatteryResult(_OutBase):
    eta_p_cruise: float
    eta_tot_cruise: float
    advance_ratio_j: float
    thrust_cruise_n: float
    thrust_takeoff_n: float
    p_el_cruise_w: float
    i_cruise_a: float
    i_sag_pk_a: float
    esc_min_a: float
    t_real_min: float
    t_field_min: float
    r_real_km: float
    s_g_asph_m: float
    s_g_grass_m: float
    roc_s0_ms: float
    voltage_collapse: bool = False
    n_motors: int = 1
    oei_thrust_margin: float | None = None


class SchrenkResult(_OutBase):
    y_stations_m: list[float]
    c_schrenk_m: list[float]
    shear_n: list[float]
    moment_nm: list[float]
    moment_simpson_nm: float
    moment_trapz_nm: float
    quadrature_diff_pct: float
    tip_deflection_m: float
    wing_twist_deg: float


class GustEnvelopePoint(_OutBase):
    label: str
    v_eas_ms: float
    n_limit_pos: float
    n_ult_pos: float
    n_limit_neg: float
    n_ult_neg: float


class LoadsResult(_OutBase):
    n_gust_vc_pos: float
    n_gust_vc_neg: float
    n_gust_vd_pos: float
    n_gust_vd_neg: float
    n_design_limit_pos: float
    n_design_ult_pos: float
    n_design_limit_neg: float
    n_design_ult_neg: float
    delta_l_ht_n: float
    l_vt_n: float
    vn_points: list[GustEnvelopePoint]
    schrenk: SchrenkResult
    tail_gust_status: str = "active"


class StructuresResult(_OutBase):
    m_root_ult_nm: float
    t_root_ult_nm: float
    i_spar_m4: float
    sigma_spar_mpa: float
    tau_spar_mpa: float
    sf_spar: float
    sf_buck: float
    m_boom_ult_nm: float
    t_boom_ult_nm: float
    theta_boom_deg: float
    sf_boom: float
    q_ult_n_per_m: float
    n_xy_cr_dry_n_per_m: float
    p_cr_garbowski_n_per_m: float
    p_f_mckee_n_per_m: float
    k_hum_80: float
    k_hum_90: float
    k_hum_env: float | None = None
    k_hum_ambient: float | None = None
    sf_skin_80: float
    sf_skin_90: float
    sf_skin_env: float | None = None
    sf_skin_ambient: float | None = None
    sf_skin_rigid: float | None = None
    sf_bear: float
    sf_shear_out: float
    sf_net_tension: float
    sf_petg_xy: float
    sf_petg_z: float
    sf_joints: float
    f_rail_n: float


class ProvenanceRecord(_OutBase):
    subsystem: str
    fidelity: FidelityLevel
    eq_ids: list[str]
    bibkeys: list[str]
    k_cal_applied: dict[str, float] = Field(default_factory=dict)


class SolveBundle(_OutBase):
    config_name: str
    caliber: Literal["limit", "bom"]
    fidelity_map: dict[str, FidelityLevel]
    atmosphere: AtmosphereResult
    geometry: GeometryResult
    mass: MassCGResult
    aerodynamics: AerodynamicsResult
    stability: StabilityResult
    propulsion: PropulsionBatteryResult
    loads: LoadsResult
    structures: StructuresResult
    redlines: RedlineReport
    diagnostics: dict[str, float] = Field(default_factory=dict)
    warnings: list[PhysicsWarning] = Field(default_factory=list)
    provenance: list[ProvenanceRecord] = Field(default_factory=list)
    taint_pct: float | None = None
    taint_breakdown: dict[str, float] = Field(default_factory=dict)


class DualCaliberBundle(_OutBase):
    limit: SolveBundle
    bom: SolveBundle
    requested_caliber: CaliberMode
    extra: dict[str, Any] = Field(default_factory=dict)
