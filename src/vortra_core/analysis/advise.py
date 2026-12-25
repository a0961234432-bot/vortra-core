"""Read-only engineering diagnostics and actionable design recommendations."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vortra_core.analysis.sensitivity import TornadoResult
from vortra_core.schema.aircraft import AircraftSpec
from vortra_core.schema.redlines import RedlineCheck
from vortra_core.schema.results import SolveBundle


class AdviseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    severity: Literal["CRITICAL", "WARN", "INFO"]
    kpi_symbol: str
    current_value: float
    target_spec: str
    message: str
    recommended_actions: list[str] = Field(default_factory=list)
    top_sensitive_levers: list[str] = Field(default_factory=list)


class AdviseReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_name: str
    caliber: Literal["limit", "bom"]
    overall_status: Literal["PASS", "WARN", "FAIL"]
    items: list[AdviseItem] = Field(default_factory=list)
    summary: str


_ADVICE_CATALOG: dict[str, tuple[str, str, list[str], list[str]]] = {
    "OEW": (
        "ADV-OEW",
        "Operating empty weight exceeds oew_max_kg limit.",
        [
            "Reduce fuselage/auxiliary mass or trim structural margins on oversized components.",
            "Optimize spar OD/thickness or switch to higher-specific-strength composite layup.",
            "Review battery pack mass vs endurance margin.",
        ],
        ["wing.span_m", "structure.spar_od_m", "battery.mass_kg"],
    ),
    "MTOW": (
        "ADV-MTOW",
        "Maximum takeoff weight exceeds mtow_limit_kg regulatory/mission ceiling.",
        [
            "Reduce payload mass or trim OEW items to restore MTOW margin.",
        ],
        ["mission.payload_kg", "wing.span_m", "battery.mass_kg"],
    ),
    "V_s": (
        "ADV-VSTALL",
        "Stall speed exceeds v_stall_req_ms; takeoff/landing margin is insufficient.",
        [
            "Increase wing area (larger span_m or lower aspect_ratio) to reduce wing loading W/S.",
            "Add high-lift flaps (flap.delta_cl_max) or select higher-CLmax airfoil.",
            "Verify surface finish quality (airfoil.f_rough) and trim download (x_cg).",
        ],
        ["wing.span_m", "wing.aspect_ratio", "flap.delta_cl_max", "airfoil.f_rough"],
    ),
    "V_s,S2": (
        "ADV-VSTALL-HOT",
        "Hot-day rough-wing stall speed (35C, -5% CLmax) exceeds v_stall_req_ms.",
        [
            "Maintain leading-edge surface smoothness (f_rough >= 0.90) before hot-day flights.",
            "Increase wing area or flap deflection to build >= 0.5 m/s hot-day stall margin.",
        ],
        ["wing.span_m", "wing.aspect_ratio", "airfoil.f_rough"],
    ),
    "SM_C1": (
        "ADV-SMC1",
        "Loaded static margin (C1) is outside the [8%, 15%] MAC stability corridor.",
        [
            "Shift payload_x_m or battery x_arm_m to move C1 CG inside [8%, 15%] MAC.",
            "Adjust tail.volume_h or tail.arm_h_m if CG travel is constrained.",
        ],
        ["mission.payload_x_m", "tail.volume_h", "tail.arm_h_m"],
    ),
    "SM_C3": (
        "ADV-SMC3",
        "Empty static margin (C3) is outside the [8%, 18%] MAC stability corridor.",
        [
            "Rebalance fixed avionics/battery x_arm_m to keep empty CG within [8%, 18%] MAC.",
            "Adjust wing.x_spar_m relative to fuselage datum.",
        ],
        ["wing.x_spar_m", "tail.volume_h", "tail.arm_h_m"],
    ),
    "SF_spar": (
        "ADV-SPAR",
        "Main spar Tsai-Hill safety factor is below 2.0 under ultimate gust/maneuver loads.",
        [
            "Increase structure.spar_od_m or spar_thickness_m to raise bending section modulus.",
            "Move wing-embedded battery outboard (wing.y_batt_m) for inertia bending relief.",
            "Use higher compressive-strength carbon layup (spar_xc_pa).",
        ],
        ["structure.spar_od_m", "structure.spar_thickness_m", "wing.y_batt_m"],
    ),
    "SF_buck": (
        "ADV-BUCK",
        "Main spar local wall buckling safety factor is below 1.50.",
        [
            "Increase spar wall thickness (spar_thickness_m) to lower R/t ratio.",
            "Add internal foam/ring stiffeners or increase hoop stiffness factor (spar_k_hoop).",
        ],
        ["structure.spar_thickness_m", "structure.spar_od_m"],
    ),
    "theta_boom": (
        "ADV-BOOM-TWIST",
        "Tail boom torsional twist exceeds 2.0 deg limit.",
        [
            "Increase structure.boom_od_m or boom_thickness_m (polar moment J ~ OD^3*t).",
            "Use higher shear-modulus ±45° braided CFRP tube (boom_g_pa).",
        ],
        ["structure.boom_od_m", "structure.boom_thickness_m", "structure.boom_g_pa"],
    ),
    "SF_boom": (
        "ADV-BOOM-SF",
        "Tail boom combined bending/torsion Tsai-Hill safety factor is below 2.0.",
        [
            "Increase boom_od_m or boom_thickness_m to handle combined V-tail/H-tail gust loads.",
        ],
        ["structure.boom_od_m", "structure.boom_thickness_m"],
    ),
    "SF_skin,80": (
        "ADV-SKIN80",
        "Corrugated skin shear-buckling SF at 80% RH is below 2.0.",
        [
            "Apply moisture-barrier coating (cardboard.coating_factor) to preserve hygrothermal stiffness.",
            "Reduce wing.rib_spacing_m to raise Seydel panel buckling critical load (~ 1/b_rib^2).",
            "Use stiffer flute profile or higher D-box torsional area.",
        ],
        ["wing.rib_spacing_m", "cardboard.coating_factor", "aspect_ratio"],
    ),
    "SF_skin,90": (
        "ADV-SKIN90",
        "Uncoated corrugated skin shear-buckling SF at 90% RH is below 2.0.",
        [
            "Apply waterproof/moisture-barrier coating (epoxy/varnish) before high-humidity operations.",
            "Reduce wing.rib_spacing_m (e.g. 0.12 m -> 0.09 m) to boost dry shear buckling margin.",
            "Increase root chord (lower aspect_ratio) to expand D-box enclosed area.",
        ],
        ["wing.rib_spacing_m", "cardboard.coating_factor", "aspect_ratio"],
    ),
    "SF_skin,rigid": (
        "ADV-SKIN-RIGID",
        "Rigid/composite wing skin shear-buckling SF is below 2.0.",
        [
            "Increase rigid_skin.t_skin_m to raise panel shear buckling resistance and lower shear stress.",
            "Reduce wing.rib_spacing_m to shorten unsupported shear panel width.",
            "Select higher-modulus/shear-allowable layup (rigid_skin.E_skin_pa, rigid_skin.tau_allow_pa) or verify coupon test data.",
        ],
        ["rigid_t_skin_m", "rigid_tau_allow_pa", "wing.rib_spacing_m"],
    ),
    "SF_joints": (
        "ADV-JOINTS",
        "Bolted or CF-PETG printed joint safety factor is below 2.0.",
        [
            "Increase joints.n_bolts or switch to double shear (n_shear=2) / thicker tab (t_joint_m).",
            "Increase CF-PETG lug count (cfpetg_n_lugs) or lug cross-section area (cfpetg_lug_area_m2).",
            "Align print layers so primary load acts along XY rather than Z interlayer axis.",
        ],
        ["joints.n_bolts", "joints.t_joint_m", "joints.cfpetg_lug_area_m2"],
    ),
    "F_rail": (
        "ADV-RAIL",
        "Belly payload rail ultimate landing load exceeds rail_limit_n.",
        [
            "Reinforce payload rail mount or reduce payload mass / landing_load_g shock factor.",
        ],
        ["mission.payload_kg", "joints.landing_load_g"],
    ),
    "I_sag,pk": (
        "ADV-ISAG",
        "Go-around peak current under DCIR voltage sag exceeds battery i_max_a rating.",
        [
            "Switch to lower-DCIR high-drain cells (e.g. Molicel P50B / Samsung 50S) or add parallel strings.",
            "Reduce propulsion.go_around_thrust_factor or cap ESC/throttle peak current.",
            "Verify pack wiring/XT90 connector resistance does not inflate battery.dcir_ohm.",
        ],
        ["battery.dcir_ohm", "battery.i_max_a", "propulsion.go_around_thrust_factor"],
    ),
    "t_real": (
        "ADV-TREAL",
        "Real flight endurance under coupled Peukert/DCIR discharge is below endurance_req_min.",
        [
            "Increase battery.capacity_ah or reduce battery.dcir_ohm / peukert_n.",
            "Optimize v_cruise_ms toward maximum endurance (minimum power) speed.",
            "Increase span_m / oswald_e or reduce cd0 to lower cruise drag and electrical power.",
        ],
        ["battery.capacity_ah", "v_cruise_ms", "span_m", "eta_tot_scale"],
    ),
    "C_D0": (
        "ADV-CD0",
        "Zero-lift drag coefficient C_D0 exceeds 0.032 diagnostic target.",
        [
            "Streamline fuselage cross-section/length and fair landing gear (gear.dq_m2).",
            "Reduce miscellaneous drag (fuselage.cd_misc) and exposed linkages.",
        ],
        ["fuselage.cd_misc", "gear.dq_m2", "fuselage.width_m"],
    ),
    "L/D": (
        "ADV-LD",
        "Cruise lift-to-drag ratio L/D is below 10.0 diagnostic target.",
        [
            "Increase aspect_ratio or wing.span_m to reduce induced drag.",
            "Lower C_D0 via cleaner fuselage/gear fairing and tune v_cruise_ms closer to (L/D)_max.",
        ],
        ["aspect_ratio", "span_m", "v_cruise_ms", "cd_misc"],
    ),
    "P_el": (
        "ADV-PEL",
        "Cruise electrical power exceeds 300 W diagnostic target.",
        [
            "Improve propeller/motor combined efficiency (eta_p, eta_em) at cruise advance ratio J.",
            "Lower cruise speed v_cruise_ms or aerodynamic drag.",
        ],
        ["v_cruise_ms", "eta_tot_scale", "cd_misc"],
    ),
    "ESC_min": (
        "ADV-ESC",
        "Recommended minimum ESC rating exceeds 100 A diagnostic target.",
        [
            "Lower peak go-around current via lower-KV motor / higher-voltage pack or throttle limiting.",
        ],
        ["battery.dcir_ohm", "propulsion.go_around_thrust_factor"],
    ),
    "S_g,asph": (
        "ADV-SG-ASPH",
        "Asphalt takeoff ground roll exceeds 50 m diagnostic target.",
        [
            "Increase static_thrust_n, add flaps, or lower stall/liftoff speed.",
        ],
        ["propulsion.static_thrust_n", "flap.delta_cl_max", "wing.span_m"],
    ),
    "S_g,grass": (
        "ADV-SG-GRASS",
        "Grass takeoff ground roll exceeds 60 m diagnostic target.",
        [
            "Increase static thrust or larger wheel diameter to reduce grass rolling resistance mu_grass.",
        ],
        ["propulsion.static_thrust_n", "gear.mu_grass", "wing.span_m"],
    ),
    "C_n_beta": (
        "ADV-CNB",
        "Directional static stability C_n_beta is below 0.060 /rad diagnostic target.",
        [
            "Increase vertical tail volume_v or tail.arm_h_m to restore weathercock stability.",
        ],
        ["tail.volume_v", "tail.ar_v", "fuselage.length_m"],
    ),
    "OEI_margin": (
        "ADV-OEI",
        "One-engine-inoperative (OEI) cruise thrust margin is below 1.0.",
        [
            "Increase propulsion.static_thrust_n per motor or add motors (n_motors) so (n_motors - 1) motors sustain cruise drag.",
            "Reduce aerodynamic drag (cd0, v_cruise_ms) or aircraft weight to lower cruise thrust required.",
        ],
        ["propulsion.static_thrust_n", "v_cruise_ms", "aspect_ratio"],
    ),
}


def _match_tornado_levers(tornado: TornadoResult | None, fallback: list[str]) -> list[str]:
    if tornado is None or not tornado.bars:
        return fallback
    top = [f"{b.parameter} (swing={b.swing:.3g})" for b in tornado.bars[:3]]
    return top


def advise(
    spec: AircraftSpec,
    bundle: SolveBundle,
    tornado: TornadoResult | None = None,
) -> AdviseReport:
    """Inspect SolveBundle redlines, warnings, and optional Tornado gradients (strictly read-only)."""
    items: list[AdviseItem] = []

    if bundle.propulsion.voltage_collapse:
        items.append(
            AdviseItem(
                id="ADV-VOLT-COLLAPSE",
                severity="CRITICAL",
                kpi_symbol="voltage_collapse",
                current_value=1.0,
                target_spec="== False",
                message="Battery suffered DCIR voltage collapse (V_ocv^2 < 4*R_DCIR*P_req).",
                recommended_actions=[
                    "Reduce battery.dcir_ohm or increase nominal/open-circuit pack voltage.",
                    "Lower cruise/peak electrical power requirement.",
                ],
                top_sensitive_levers=_match_tornado_levers(
                    tornado, ["battery.dcir_ohm", "battery.nominal_voltage_v", "v_cruise_ms"]
                ),
            )
        )

    all_checks: list[RedlineCheck] = [*bundle.redlines.hard_checks, *bundle.redlines.diagnostic_checks]
    for chk in all_checks:
        if chk.passed:
            continue
        severity: Literal["CRITICAL", "WARN", "INFO"] = (
            "CRITICAL" if chk.status == "FAIL" else "WARN"
        )
        cat = _ADVICE_CATALOG.get(chk.symbol)
        if cat is not None:
            adv_id, msg, actions, fallback_levers = cat
            if spec.tail.tail_type == "tailless" and chk.symbol == "SM_C1":
                msg = "Loaded static margin (C1) is outside the [5%, 12%] MAC tailless stability corridor."
                actions = [
                    "Shift payload_x_m, battery x_arm_m, or wing.x_spar_m to move C1 CG inside [5%, 12%] MAC.",
                    "Adjust wing.sweep_qc_deg or airfoil reflex camber if CG travel is constrained.",
                ]
                fallback_levers = ["mission.payload_x_m", "wing.x_spar_m", "wing.sweep_qc_deg"]
            elif spec.tail.tail_type == "tailless" and chk.symbol == "SM_C3":
                msg = "Empty static margin (C3) is outside the [5%, 15%] MAC tailless stability corridor."
                actions = [
                    "Rebalance fixed avionics/battery x_arm_m to keep empty CG within [5%, 15%] MAC.",
                    "Adjust wing.x_spar_m or wing.sweep_qc_deg relative to fuselage datum.",
                ]
                fallback_levers = ["wing.x_spar_m", "wing.sweep_qc_deg", "battery.mass_kg"]
        else:
            adv_id = f"ADV-{chk.symbol}"
            msg = f"{chk.name} ({chk.symbol}={chk.value:.4g} {chk.unit}) missed target {chk.threshold}."
            actions = [f"Adjust design parameters governing {chk.symbol} to recover margin ({chk.threshold})."]
            fallback_levers = []

        items.append(
            AdviseItem(
                id=adv_id,
                severity=severity,
                kpi_symbol=chk.symbol,
                current_value=float(chk.value),
                target_spec=chk.threshold,
                message=msg,
                recommended_actions=actions,
                top_sensitive_levers=_match_tornado_levers(tornado, fallback_levers),
            )
        )

    if bundle.loads.schrenk.quadrature_diff_pct >= 0.5:
        items.append(
            AdviseItem(
                id="ADV-QUADRATURE",
                severity="WARN",
                kpi_symbol="quadrature_diff_pct",
                current_value=float(bundle.loads.schrenk.quadrature_diff_pct),
                target_spec="< 0.5%",
                message="Schrenk Trapezoidal vs Simpson root moment residual >= 0.5%; refine integration grid.",
                recommended_actions=["Increase Schrenk integration points (N_int >= 40)."],
                top_sensitive_levers=["loads.n_int"],
            )
        )

    for w in bundle.warnings:
        items.append(
            AdviseItem(
                id=f"ADV-{w.code}",
                severity="INFO" if w.code == "EXTRAPOLATION_WARN" else "WARN",
                kpi_symbol=w.parameter or w.subsystem,
                current_value=float(w.value) if w.value is not None else 0.0,
                target_spec=f"{w.bounds}" if w.bounds is not None else "within bounds",
                message=w.message,
                recommended_actions=[
                    f"Verify {w.subsystem}.{w.parameter} against empirical bounds or add L2/L3 test data."
                ],
                top_sensitive_levers=[f"{w.subsystem}.{w.parameter}"] if w.parameter else [],
            )
        )

    has_crit = any(it.severity == "CRITICAL" for it in items)
    has_warn = any(it.severity == "WARN" for it in items)
    overall: Literal["PASS", "WARN", "FAIL"] = "FAIL" if has_crit else ("WARN" if has_warn else "PASS")

    n_crit = sum(1 for it in items if it.severity == "CRITICAL")
    n_warn = sum(1 for it in items if it.severity == "WARN")
    n_info = sum(1 for it in items if it.severity == "INFO")
    summary = (
        f"{spec.name} ({bundle.caliber}): status={overall} | "
        f"{n_crit} CRITICAL, {n_warn} WARN, {n_info} INFO advisories."
    )

    return AdviseReport(
        config_name=spec.name,
        caliber=bundle.caliber,
        overall_status=overall,
        items=items,
        summary=summary,
    )
