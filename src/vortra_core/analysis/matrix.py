"""Multi-configuration comparison matrix, 7 Red-Team scenarios (S0-S6b), and T/W-W/S constraints."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from vortra_core.calibration.ingestors import ingest_thrust_stand
from vortra_core.exceptions import PhysicsDomainError, PhysicsValidationError
from vortra_core.physics.atmosphere import G0_MS2
from vortra_core.physics.propulsion import PropellerJCurve
from vortra_core.physics.solver import DefaultFidelityProvider, FidelityProvider, solve_single
from vortra_core.schema.aircraft import AircraftSpec, BatterySpec, FidelityLevel


class _MatrixBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConfigComparisonRow(_MatrixBase):
    config_name: str
    description: str
    caliber: Literal["limit", "bom"]
    mode: str
    span_m: float
    aspect_ratio: float
    s_w_m2: float
    oew_kg: float
    mtow_des_kg: float
    w_act_kg: float
    v_stall_ms: float
    v_stall_s2_ms: float
    cd0: float
    oswald_e: float
    l_over_d: float
    sm_c1: float
    sm_c3: float
    c_n_beta: float
    p_el_cruise_w: float
    i_sag_pk_a: float
    t_real_min: float
    r_real_km: float
    s_g_asph_m: float
    roc_s0_ms: float
    sf_spar: float
    sf_buck: float
    theta_boom_deg: float
    sf_boom: float
    sf_skin_80: float
    sf_skin_90: float
    sf_joints: float
    f_rail_n: float
    taint_pct: float | None = None
    hard_passed: bool
    open_warns: list[str] = Field(default_factory=list)
    open_fails: list[str] = Field(default_factory=list)


class ComparisonMatrix(_MatrixBase):
    mode: str
    caliber: Literal["limit", "bom"]
    configs: list[str]
    rows: list[ConfigComparisonRow]

    def summary_table(self) -> list[dict[str, Any]]:
        return [r.model_dump(mode="json") for r in self.rows]

    def to_markdown(self) -> str:
        lines = [
            f"# Multi-Configuration Comparison Matrix ({self.mode} | {self.caliber} caliber)",
            "",
            "| Config | OEW (kg) | W_act (kg) | AR | Vs (m/s) | L/D | SM_C1 (%) | t_real (min) | SF_spar | SF_skin80 | Taint (%) | Redlines |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
        for r in self.rows:
            taint_str = f"{r.taint_pct:.1f}%" if r.taint_pct is not None else "N/A"
            status = "PASS" if r.hard_passed else f"WARN/FAIL ({len(r.open_warns)+len(r.open_fails)})"
            lines.append(
                f"| `{r.config_name}` | {r.oew_kg:.3f} | {r.w_act_kg:.3f} | {r.aspect_ratio:.2f} | "
                f"{r.v_stall_ms:.2f} | {r.l_over_d:.2f} | {r.sm_c1*100:.1f}% | "
                f"{r.t_real_min:.2f} | {r.sf_spar:.2f} | {r.sf_skin_80:.2f} | {taint_str} | {status} |"
            )
        return "\n".join(lines)


def _load_spec(item: AircraftSpec | str | Path) -> AircraftSpec:
    if isinstance(item, AircraftSpec):
        return item
    return AircraftSpec.from_yaml(item)


def compare_configs(
    specs: Sequence[AircraftSpec | str | Path],
    mode: FidelityLevel | None = "L1",
    caliber: Literal["limit", "bom"] = "limit",
    provider: FidelityProvider | None = None,
) -> ComparisonMatrix:
    """Solve multiple aircraft configurations and return a unified KPI & redline matrix."""
    if not specs:
        raise PhysicsValidationError("compare_configs requires at least one AircraftSpec or YAML path")

    rows: list[ConfigComparisonRow] = []
    names: list[str] = []
    for item in specs:
        spec = _load_spec(item)
        bundle = solve_single(spec, mode=mode, caliber=caliber, provider=provider)
        names.append(spec.name)
        rows.append(
            ConfigComparisonRow(
                config_name=spec.name,
                description=spec.description,
                caliber=caliber,
                mode=mode or "per-subsystem",
                span_m=spec.wing.span_m,
                aspect_ratio=spec.wing.aspect_ratio,
                s_w_m2=bundle.geometry.s_w_m2,
                oew_kg=bundle.mass.oew_kg,
                mtow_des_kg=bundle.mass.mtow_des_kg,
                w_act_kg=bundle.mass.w_act_kg,
                v_stall_ms=bundle.aerodynamics.v_stall_ms,
                v_stall_s2_ms=bundle.aerodynamics.v_stall_s2_ms,
                cd0=bundle.aerodynamics.cd0,
                oswald_e=bundle.aerodynamics.oswald_e,
                l_over_d=bundle.aerodynamics.l_over_d,
                sm_c1=bundle.stability.sm_c1,
                sm_c3=bundle.stability.sm_c3,
                c_n_beta=bundle.stability.c_n_beta,
                p_el_cruise_w=bundle.propulsion.p_el_cruise_w,
                i_sag_pk_a=bundle.propulsion.i_sag_pk_a,
                t_real_min=bundle.propulsion.t_real_min,
                r_real_km=bundle.propulsion.r_real_km,
                s_g_asph_m=bundle.propulsion.s_g_asph_m,
                roc_s0_ms=bundle.propulsion.roc_s0_ms,
                sf_spar=bundle.structures.sf_spar,
                sf_buck=bundle.structures.sf_buck,
                theta_boom_deg=bundle.structures.theta_boom_deg,
                sf_boom=bundle.structures.sf_boom,
                sf_skin_80=bundle.structures.sf_skin_80,
                sf_skin_90=bundle.structures.sf_skin_90,
                sf_joints=bundle.structures.sf_joints,
                f_rail_n=bundle.structures.f_rail_n,
                taint_pct=bundle.taint_pct,
                hard_passed=bundle.redlines.hard_passed,
                open_warns=list(bundle.redlines.open_warns),
                open_fails=list(bundle.redlines.open_fails),
            )
        )

    return ComparisonMatrix(
        mode=mode or "per-subsystem",
        caliber=caliber,
        configs=names,
        rows=rows,
    )


class RedTeamScenarioResult(_MatrixBase):
    scenario_id: str
    description: str
    caliber: Literal["limit", "bom"]
    temperature_c: float
    v_cruise_ms: float
    w_act_kg: float
    rho_kg_m3: float
    v_stall_ms: float
    drag_cruise_n: float
    p_el_cruise_w: float
    t_real_min: float
    roc_s0_ms: float
    sf_spar: float
    sf_skin_80: float
    hard_passed: bool
    open_warns: list[str] = Field(default_factory=list)
    open_fails: list[str] = Field(default_factory=list)
    note: str = ""


class RedTeamReport(_MatrixBase):
    config_name: str
    mode: str
    scenarios: list[RedTeamScenarioResult]
    by_id: dict[str, RedTeamScenarioResult] = Field(default_factory=dict)


def run_redteam_scenarios(
    spec: AircraftSpec,
    mode: FidelityLevel = "L1",
    provider: FidelityProvider | None = None,
) -> RedTeamReport:
    """Run the 7 pre-registered coupled Red-Team stress scenarios S0..S6b."""
    base_bundle = solve_single(spec, mode=mode, caliber="limit", provider=provider)
    base_cd0 = base_bundle.aerodynamics.cd0
    v_nom = spec.mission.v_cruise_ms

    raw_s6b_vcr = min(15.0, v_nom) if v_nom >= 15.0 else 0.75 * v_nom
    if raw_s6b_vcr <= spec.mission.v_stall_req_ms:
        s6b_vcr = min(
            v_nom,
            max(
                1.05 * spec.mission.v_stall_req_ms,
                0.5 * (spec.mission.v_stall_req_ms + v_nom),
            ),
        )
    else:
        s6b_vcr = raw_s6b_vcr

    # Scenario definitions matching workbook 06_紅隊壓力與敏感度 (S0..S6b)
    # (id, desc, caliber, temp_c, v_cr, cd0_mult, clmax_mult, thrust_mult, volt_scale)
    defs: list[tuple[str, str, Literal["limit", "bom"], float, float, float, float, float, float]] = [
        ("S0", "Baseline design weight (MTOW_des, 25C, V_cr)", "bom", 25.0, v_nom, 1.0, 1.0, 1.0, 1.0),
        ("S1", "Limit MTOW full load (W_lim, 25C, V_cr)", "limit", 25.0, v_nom, 1.0, 1.0, 1.0, 1.0),
        (
            "S2",
            "Hot-day rough stall boundary (35C, W_lim, rough -5%, CD0 +5%)",
            "limit",
            35.0,
            v_nom,
            1.05,
            0.95,
            0.93,
            1.0,
        ),
        ("S3", "High-drag full load (25C, W_lim, CD0 +10%)", "limit", 25.0, v_nom, 1.10, 1.0, 1.0, 1.0),
        (
            "S4",
            "Extreme hot & high-drag cruise (35C, W_lim, CD0 +10%, rough -5%)",
            "limit",
            35.0,
            v_nom,
            1.10,
            0.95,
            0.90,
            1.0,
        ),
        (
            "S5",
            "Extreme dash & climb redline (35C, W_lim, +10% V_cr, CD0 +10%)",
            "limit",
            35.0,
            v_nom * 1.10,
            1.10,
            0.95,
            0.81,
            1.0,
        ),
        (
            "S6b",
            "Low-voltage go-around (19.8V equiv, 35C, W_lim, 15 m/s, T -15%)",
            "limit",
            35.0,
            s6b_vcr,
            1.05,
            0.95,
            0.85,
            19.8 / 21.6,
        ),
    ]

    results: list[RedTeamScenarioResult] = []
    by_id: dict[str, RedTeamScenarioResult] = {}

    for sid, desc, cal, temp_c, v_cr, cd0_mult, clmax_mult, thrust_mult, volt_scale in defs:
        try:
            sc_spec = spec.model_copy(deep=True)
            sc_spec.mission.temperature_c = temp_c
            sc_spec.mission.v_cruise_ms = v_cr
            sc_spec.airfoil.f_rough = min(1.0, sc_spec.airfoil.f_rough * clmax_mult)
            if cd0_mult != 1.0:
                sc_spec.fuselage.cd_misc = sc_spec.fuselage.cd_misc + (cd0_mult - 1.0) * base_cd0
            sc_spec.propulsion.static_thrust_n = sc_spec.propulsion.static_thrust_n * thrust_mult
            if volt_scale != 1.0:
                batt_data = sc_spec.battery.model_dump(mode="python")
                new_v_nom = batt_data["nominal_voltage_v"] * volt_scale
                new_v0 = (
                    batt_data["V_0_v"] * volt_scale
                    if batt_data["V_0_v"] is not None
                    else None
                )
                new_ga = batt_data["go_around_ocv_v"] * volt_scale
                min_scaled_v = min(new_v_nom, new_v0) if new_v0 is not None else new_v_nom
                batt_data["nominal_voltage_v"] = new_v_nom
                batt_data["V_0_v"] = new_v0
                batt_data["go_around_ocv_v"] = new_ga
                if batt_data["V_cutoff_v"] >= min_scaled_v:
                    batt_data["V_cutoff_v"] = batt_data["V_cutoff_v"] * volt_scale
                sc_spec.battery = BatterySpec.model_validate(batt_data)

            b = solve_single(sc_spec, mode=mode, caliber=cal, provider=provider)
            item = RedTeamScenarioResult(
                scenario_id=sid,
                description=desc,
                caliber=cal,
                temperature_c=temp_c,
                v_cruise_ms=v_cr,
                w_act_kg=b.mass.w_act_kg,
                rho_kg_m3=b.atmosphere.rho_kg_m3,
                v_stall_ms=b.aerodynamics.v_stall_ms,
                drag_cruise_n=b.aerodynamics.drag_cruise_n,
                p_el_cruise_w=b.propulsion.p_el_cruise_w,
                t_real_min=b.propulsion.t_real_min,
                roc_s0_ms=b.propulsion.roc_s0_ms,
                sf_spar=b.structures.sf_spar,
                sf_skin_80=b.structures.sf_skin_80,
                hard_passed=b.redlines.hard_passed,
                open_warns=list(b.redlines.open_warns),
                open_fails=list(b.redlines.open_fails),
            )
        except (PhysicsDomainError, PhysicsValidationError) as exc:
            item = RedTeamScenarioResult(
                scenario_id=sid,
                description=desc,
                caliber=cal,
                temperature_c=temp_c,
                v_cruise_ms=v_cr,
                w_act_kg=spec.mission.mtow_limit_kg if cal == "limit" else base_bundle.mass.mtow_des_kg,
                rho_kg_m3=base_bundle.atmosphere.rho_kg_m3,
                v_stall_ms=0.0,
                drag_cruise_n=0.0,
                p_el_cruise_w=0.0,
                t_real_min=0.0,
                roc_s0_ms=0.0,
                sf_spar=0.0,
                sf_skin_80=0.0,
                hard_passed=False,
                open_fails=[f"DOMAIN_ERROR: {exc}"],
                note=str(exc),
            )
        results.append(item)
        by_id[sid] = item

    return RedTeamReport(
        config_name=spec.name,
        mode=mode,
        scenarios=results,
        by_id=by_id,
    )


class ConstraintDiagramResult(_MatrixBase):
    config_name: str
    ws_grid_pa: list[float]
    curves: dict[str, list[float]]
    ws_stall_pa: float
    tw_required_envelope: list[float]
    operating_point: tuple[float, float]
    operating_point_feasible: bool
    feasible_ws_range: tuple[float, float] | None
    thrust_lapse_cruise: float
    thrust_lapse_climb: float
    thrust_lapse_takeoff: float
    thrust_lapse_takeoff_op: float
    n_turn: float
    bank_angle_deg: float
    s_g_max_m: float
    roc_target_ms: float


def compute_tw_ws_constraints(
    spec: AircraftSpec,
    *,
    ws_min_pa: float = 30.0,
    ws_max_pa: float = 200.0,
    n_points: int = 80,
    bank_angle_deg: float = 45.0,
    s_g_max_m: float = 50.0,
    roc_target_ms: float | None = None,
    mu_roll: float | None = None,
    mode: FidelityLevel = "L1",
    caliber: Literal["limit", "bom"] = "limit",
    provider: FidelityProvider | None = None,
) -> ConstraintDiagramResult:
    """Compute Raymer 5-curve T/W-W/S constraint diagram with J-curve thrust lapse."""
    if ws_min_pa <= 0.0 or ws_max_pa <= ws_min_pa:
        raise PhysicsValidationError(
            f"Invalid W/S range [{ws_min_pa}, {ws_max_pa}]: require 0 < ws_min < ws_max"
        )
    if n_points < 5:
        raise PhysicsValidationError(f"n_points must be >= 5, got {n_points}")
    if not (0.0 <= bank_angle_deg < 89.0):
        raise PhysicsValidationError(f"bank_angle_deg must be in [0, 89), got {bank_angle_deg}")
    if s_g_max_m <= 0.0:
        raise PhysicsValidationError(f"s_g_max_m must be > 0, got {s_g_max_m}")

    bundle = solve_single(spec, mode=mode, caliber=caliber, provider=provider)
    rho = bundle.atmosphere.rho_kg_m3
    cl_max = bundle.aerodynamics.cl_max_eff
    cd0 = bundle.aerodynamics.cd0
    e_osw = bundle.aerodynamics.oswald_e
    ar = spec.wing.aspect_ratio
    s_w = bundle.geometry.s_w_m2
    w_act = bundle.mass.w_act_kg
    v_cr = spec.mission.v_cruise_ms
    v_s_req = spec.mission.v_stall_req_ms
    roc_tgt = spec.mission.roc_target_ms if roc_target_ms is None else float(roc_target_ms)
    mu_use = spec.gear.mu_asphalt if mu_roll is None else float(mu_roll)

    prov = provider or DefaultFidelityProvider()
    if mode in ("L2", "L3") and prov.has_l2_data("propulsion", spec):
        prop_model: Any = ingest_thrust_stand(
            prov.get_l2_payload("propulsion", spec),
            diameter_m=spec.propulsion.diameter_m,
            rho_kg_m3=rho,
            eta_em=spec.propulsion.eta_em,
        )
    else:
        prop_model = PropellerJCurve(
            diameter_m=spec.propulsion.diameter_m,
            pitch_m=spec.propulsion.pitch_m,
            static_thrust_n=spec.propulsion.static_thrust_n,
            eta_p_nom=spec.propulsion.eta_p,
            rpm_nominal=spec.propulsion.rpm_nominal,
        )

    n_motors = spec.propulsion.n_motors
    t0_eval = prop_model.eval_thrust_power(0.0, spec.propulsion.rpm_nominal, rho)
    t0_avail = max(float(t0_eval["thrust_n"]) * n_motors, 1e-6)

    def _thrust_lapse(v_ms: float | np.ndarray) -> np.ndarray:
        ev = prop_model.eval_thrust_power(v_ms, spec.propulsion.rpm_nominal, rho)
        t_v = np.asarray(ev["thrust_n"], dtype=np.float64) * n_motors
        return np.maximum(t_v / t0_avail, 0.05)

    ws_grid = np.linspace(ws_min_pa, ws_max_pa, n_points, dtype=np.float64)
    k_ind = 1.0 / (math.pi * ar * e_osw)

    # 1. Stall wing-loading limit
    ws_stall_pa = 0.5 * rho * (v_s_req**2) * cl_max

    # 2. Cruise constraint
    q_cr = 0.5 * rho * (v_cr**2)
    lapse_cr = float(_thrust_lapse(v_cr))
    tw_cruise = (q_cr * cd0 / ws_grid + k_ind * ws_grid / q_cr) / lapse_cr

    # 3. Climb constraint (ROC_tgt)
    v_climb = max(1.25 * v_s_req, 0.75 * v_cr)
    q_cl = 0.5 * rho * (v_climb**2)
    lapse_cl = float(_thrust_lapse(v_climb))
    tw_climb = (roc_tgt / v_climb + q_cl * cd0 / ws_grid + k_ind * ws_grid / q_cl) / lapse_cl

    # 4. Sustained turn constraint (n_turn = 1 / cos(phi))
    n_turn = 1.0 / math.cos(math.radians(bank_angle_deg))
    tw_turn = (q_cr * cd0 / ws_grid + (n_turn**2) * k_ind * ws_grid / q_cr) / lapse_cr

    # 5. Takeoff ground roll constraint with ground effect & J(0.7 * V_LOF) lapse
    v_lof_grid = 1.15 * np.sqrt(2.0 * ws_grid / (rho * cl_max))
    lapse_to_grid = _thrust_lapse(0.7 * v_lof_grid)
    ge_ratio = 16.0 * spec.gear.z_cg_m / spec.wing.span_m
    phi_ge = (ge_ratio**2) / (1.0 + ge_ratio**2)
    cd_to = cd0 + phi_ge * ((0.7 * cl_max) ** 2) * k_ind
    tw_takeoff = (
        1.44 * ws_grid / (G0_MS2 * rho * cl_max * s_g_max_m)
        + ((0.7 * 1.15) ** 2) * cd_to / cl_max
        + mu_use
    ) / lapse_to_grid

    tw_env = np.maximum.reduce([tw_cruise, tw_climb, tw_turn, tw_takeoff])

    weight_n = w_act * G0_MS2
    ws_op = weight_n / s_w
    tw_op = t0_avail / weight_n
    lapse_to_op = float(_thrust_lapse(0.7 * bundle.aerodynamics.v_lof_ms))

    feas_mask = (ws_grid <= ws_stall_pa) & (tw_env <= tw_op)
    if bool(np.any(feas_mask)):
        ws_feas = ws_grid[feas_mask]
        feas_range: tuple[float, float] | None = (float(ws_feas[0]), float(ws_feas[-1]))
    else:
        feas_range = None

    tw_req_at_op = float(np.interp(ws_op, ws_grid, tw_env))
    op_feasible = (ws_op <= ws_stall_pa) and (tw_op >= tw_req_at_op)

    return ConstraintDiagramResult(
        config_name=spec.name,
        ws_grid_pa=[float(x) for x in ws_grid],
        curves={
            "cruise": [float(x) for x in tw_cruise],
            "climb": [float(x) for x in tw_climb],
            "turn": [float(x) for x in tw_turn],
            "takeoff_roll": [float(x) for x in tw_takeoff],
        },
        ws_stall_pa=float(ws_stall_pa),
        tw_required_envelope=[float(x) for x in tw_env],
        operating_point=(float(ws_op), float(tw_op)),
        operating_point_feasible=bool(op_feasible),
        feasible_ws_range=feas_range,
        thrust_lapse_cruise=lapse_cr,
        thrust_lapse_climb=lapse_cl,
        thrust_lapse_takeoff=lapse_to_op,
        thrust_lapse_takeoff_op=lapse_to_op,
        n_turn=float(n_turn),
        bank_angle_deg=float(bank_angle_deg),
        s_g_max_m=float(s_g_max_m),
        roc_target_ms=float(roc_tgt),
    )
