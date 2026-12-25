"""Pre-registered hard redlines and diagnostic target evaluators."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from vortra_core.schema.aircraft import AircraftSpec
    from vortra_core.schema.results import SolveBundle

RedlineStatus = Literal["PASS", "WARN", "FAIL", "N/A"]
RedlineTier = Literal["hard", "diagnostic"]


class RedlineCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    symbol: str
    tier: RedlineTier
    value: float
    unit: str
    threshold: str
    passed: bool
    status: RedlineStatus
    margin: float
    note: str = ""


class RedlineReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hard_passed: bool
    hard_checks: list[RedlineCheck]
    diagnostic_checks: list[RedlineCheck]
    open_warns: list[str]
    open_fails: list[str]


def _ge(
    name: str,
    symbol: str,
    value: float,
    limit: float,
    unit: str,
    tier: RedlineTier,
    warn_on_fail: bool = False,
    note: str = "",
) -> RedlineCheck:
    ok = value >= limit
    status: RedlineStatus = "PASS" if ok else ("WARN" if (tier == "diagnostic" or warn_on_fail) else "FAIL")
    return RedlineCheck(
        name=name,
        symbol=symbol,
        tier=tier,
        value=float(value),
        unit=unit,
        threshold=f">= {limit}",
        passed=ok,
        status=status,
        margin=float(value - limit),
        note=note,
    )


def _le(
    name: str,
    symbol: str,
    value: float,
    limit: float,
    unit: str,
    tier: RedlineTier,
    warn_on_fail: bool = False,
    note: str = "",
) -> RedlineCheck:
    ok = value <= limit
    status: RedlineStatus = "PASS" if ok else ("WARN" if (tier == "diagnostic" or warn_on_fail) else "FAIL")
    return RedlineCheck(
        name=name,
        symbol=symbol,
        tier=tier,
        value=float(value),
        unit=unit,
        threshold=f"<= {limit}",
        passed=ok,
        status=status,
        margin=float(limit - value),
        note=note,
    )


def _band(
    name: str,
    symbol: str,
    value: float,
    lo: float,
    hi: float,
    unit: str,
    tier: RedlineTier,
    note: str = "",
) -> RedlineCheck:
    ok = lo <= value <= hi
    status: RedlineStatus = "PASS" if ok else ("WARN" if tier == "diagnostic" else "FAIL")
    margin = float(min(value - lo, hi - value))
    return RedlineCheck(
        name=name,
        symbol=symbol,
        tier=tier,
        value=float(value),
        unit=unit,
        threshold=f"[{lo}, {hi}]",
        passed=ok,
        status=status,
        margin=margin,
        note=note,
    )


def _na(
    name: str,
    symbol: str,
    value: float,
    threshold_label: str,
    unit: str,
    tier: RedlineTier,
    note: str = "",
) -> RedlineCheck:
    return RedlineCheck(
        name=name,
        symbol=symbol,
        tier=tier,
        value=float(value),
        unit=unit,
        threshold=threshold_label,
        passed=True,
        status="N/A",
        margin=0.0,
        note=note,
    )


def evaluate_redlines(spec: AircraftSpec, bundle: SolveBundle) -> RedlineReport:
    """Evaluate all 15 locked hard redlines and topology-aware diagnostic targets."""
    m = spec.mission
    is_tailless = spec.tail.tail_type == "tailless"
    is_rigid_skin = spec.structure.skin_mode == "composite_or_rigid"
    sm_c1_lo, sm_c1_hi = (0.05, 0.12) if is_tailless else (0.08, 0.15)
    sm_c3_lo, sm_c3_hi = (0.05, 0.15) if is_tailless else (0.08, 0.18)

    t_real_check = _ge(
        "Real Flight Endurance",
        "t_real",
        bundle.propulsion.t_real_min,
        m.endurance_req_min,
        "min",
        "hard",
    )
    if bundle.propulsion.voltage_collapse:
        t_real_check = t_real_check.model_copy(
            update={
                "passed": False,
                "status": "FAIL",
                "note": "Voltage collapse occurred; endurance invalid",
            }
        )

    theta_boom_check = (
        _na(
            "Tail Boom Twist Angle",
            "theta_boom",
            bundle.structures.theta_boom_deg,
            "N/A (tailless)",
            "deg",
            "hard",
            note="N/A (tailless)",
        )
        if is_tailless
        else _le("Tail Boom Twist Angle", "theta_boom", bundle.structures.theta_boom_deg, 2.0, "deg", "hard")
    )
    sf_boom_check = (
        _na(
            "Tail Boom Tsai-Hill SF",
            "SF_boom",
            bundle.structures.sf_boom,
            "N/A (tailless)",
            "-",
            "hard",
            note="N/A (tailless)",
        )
        if is_tailless
        else _ge("Tail Boom Tsai-Hill SF", "SF_boom", bundle.structures.sf_boom, 2.0, "-", "hard")
    )

    if is_rigid_skin:
        sf_rigid_val = (
            bundle.structures.sf_skin_rigid
            if bundle.structures.sf_skin_rigid is not None
            else bundle.structures.sf_skin_80
        )
        skin_primary_check = _ge(
            "Rigid Skin Shear/Buckling SF",
            "SF_skin,rigid",
            sf_rigid_val,
            2.0,
            "-",
            "hard",
            note=f"confidence_tier={spec.rigid_skin.confidence_tier}",
        )
        skin_secondary_check = _na(
            "Skin Hygrothermal SF (RH 90%)",
            "SF_skin,90",
            bundle.structures.sf_skin_90,
            "N/A (rigid skin)",
            "-",
            "hard",
            note="N/A (rigid skin)",
        )
    else:
        skin_primary_check = _ge(
            "Corrugated Skin SF (RH 80%)",
            "SF_skin,80",
            bundle.structures.sf_skin_80,
            2.0,
            "-",
            "hard",
        )
        skin_secondary_check = _ge(
            "Corrugated Skin SF (RH 90%, uncoated)",
            "SF_skin,90",
            bundle.structures.sf_skin_90,
            2.0,
            "-",
            "hard",
            warn_on_fail=True,
            note="Requires moisture barrier coating if < 2.0",
        )

    hard: list[RedlineCheck] = [
        _le("Operating Empty Weight", "OEW", bundle.mass.oew_kg, m.oew_max_kg, "kg", "hard"),
        _le(
            "Maximum Takeoff Weight",
            "MTOW",
            bundle.mass.w_act_kg,
            m.mtow_limit_kg,
            "kg",
            "hard",
        ),
        _le(
            "Stall Speed (25C)",
            "V_s",
            bundle.aerodynamics.v_stall_ms,
            m.v_stall_req_ms,
            "m/s",
            "hard",
        ),
        _band(
            "Static Margin Loaded (C1)",
            "SM_C1",
            bundle.stability.sm_c1,
            sm_c1_lo,
            sm_c1_hi,
            "MAC",
            "hard",
        ),
        _band(
            "Static Margin Empty (C3)",
            "SM_C3",
            bundle.stability.sm_c3,
            sm_c3_lo,
            sm_c3_hi,
            "MAC",
            "hard",
        ),
        _ge("Main Spar Tsai-Hill SF", "SF_spar", bundle.structures.sf_spar, 2.0, "-", "hard"),
        _ge(
            "Main Spar Local Buckling SF",
            "SF_buck",
            bundle.structures.sf_buck,
            1.50,
            "-",
            "hard",
        ),
        theta_boom_check,
        sf_boom_check,
        skin_primary_check,
        skin_secondary_check,
        _ge("Bolted/Printed Joints SF", "SF_joints", bundle.structures.sf_joints, 2.0, "-", "hard"),
        _le(
            "Belly Payload Rail Limit Load",
            "F_rail",
            bundle.structures.f_rail_n,
            spec.joints.rail_limit_n,
            "N",
            "hard",
        ),
        _le(
            "Go-Around Peak Current (DCIR sag)",
            "I_sag,pk",
            bundle.propulsion.i_sag_pk_a,
            spec.battery.i_max_a,
            "A",
            "hard",
            warn_on_fail=True,
        ),
        t_real_check,
    ]

    diag: list[RedlineCheck] = [
        _le("Zero-Lift Drag Coefficient", "C_D0", bundle.aerodynamics.cd0, 0.032, "-", "diagnostic"),
        _ge("Cruise Lift-to-Drag Ratio", "L/D", bundle.aerodynamics.l_over_d, 10.0, "-", "diagnostic"),
        _le(
            "Cruise Electrical Power",
            "P_el",
            bundle.propulsion.p_el_cruise_w,
            300.0,
            "W",
            "diagnostic",
        ),
        _le(
            "Hot-Day Rough Stall Speed (35C, -5% CLmax)",
            "V_s,S2",
            bundle.aerodynamics.v_stall_s2_ms,
            m.v_stall_req_ms,
            "m/s",
            "diagnostic",
        ),
        _le(
            "Minimum Recommended ESC Rating",
            "ESC_min",
            bundle.propulsion.esc_min_a,
            100.0,
            "A",
            "diagnostic",
        ),
        _le(
            "Asphalt Takeoff Ground Roll",
            "S_g,asph",
            bundle.propulsion.s_g_asph_m,
            50.0,
            "m",
            "diagnostic",
        ),
        _le(
            "Grass Takeoff Ground Roll",
            "S_g,grass",
            bundle.propulsion.s_g_grass_m,
            60.0,
            "m",
            "diagnostic",
        ),
        _ge(
            "Directional Static Stability",
            "C_n_beta",
            bundle.stability.c_n_beta,
            0.060,
            "1/rad",
            "diagnostic",
        ),
    ]
    if spec.propulsion.n_motors >= 2:
        diag.append(
            _ge(
                "OEI Cruise Thrust Margin",
                "OEI_margin",
                float(bundle.propulsion.oei_thrust_margin or 0.0),
                1.0,
                "-",
                "diagnostic",
                note=f"n_motors={spec.propulsion.n_motors}",
            )
        )

    hard_passed = all(c.passed for c in hard)
    open_warns = [f"{c.symbol}={c.value:.4g} ({c.threshold})" for c in [*hard, *diag] if c.status == "WARN"]
    open_fails = [f"{c.symbol}={c.value:.4g} ({c.threshold})" for c in [*hard, *diag] if c.status == "FAIL"]

    return RedlineReport(
        hard_passed=hard_passed,
        hard_checks=hard,
        diagnostic_checks=diag,
        open_warns=open_warns,
        open_fails=open_fails,
    )
