"""Propulsion module: J-curve PCHIP/analytical model, BEMT plugin protocol, and takeoff roll."""

from __future__ import annotations

import csv
import math
from numbers import Integral
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from scipy.interpolate import PchipInterpolator

from vortra_core.exceptions import ExtrapolationWarning, PhysicsDomainError, PhysicsValidationError
from vortra_core.physics.atmosphere import (
    G0_MS2,
    L0_RHO_25C,
    as_float64,
    is_scalar_value,
    maybe_scalar,
    require_nonneg,
    require_positive,
)
from vortra_core.physics.battery import (
    solve_dcir_current,
    traub_closed_form_endurance_min,
    traub_coupled_stepping,
)
from vortra_core.rag.registry import check_equation_bounds
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel


class PropulsionPlugin(Protocol):
    """Abstract protocol enabling future BEMT or external propeller models."""

    def eval_thrust_power(
        self,
        airspeed_ms: float | np.ndarray,
        rpm: float | np.ndarray,
        rho_kg_m3: float | np.ndarray,
    ) -> dict[str, Any]: ...


def _analytical_eta_p(
    j: np.ndarray,
    j0: float,
    j_peak: float,
    eta_p_nom: float | np.ndarray,
) -> np.ndarray:
    """Asymmetric propeller efficiency curve peaking at j_peak with max == eta_p_nom."""
    a_exp = j_peak / (j0 - j_peak)
    in_open = (j > 0.0) & (j < j0)
    j_safe = np.where(in_open, j, j_peak)
    return np.where(
        in_open,
        eta_p_nom * np.power(j_safe / j_peak, a_exp) * ((j0 - j_safe) / (j0 - j_peak)),
        0.0,
    )


class PropellerJCurve:
    """Dimensionless J = V / (n * D) propeller model with PCHIP CSV or analytical fallback."""

    def __init__(
        self,
        diameter_m: float,
        pitch_m: float,
        static_thrust_n: float,
        eta_p_nom: float,
        rpm_nominal: float = 6500.0,
        csv_path: str | Path | None = None,
        eta_em: float = 0.84,
    ) -> None:
        self.diameter_m = float(require_positive(diameter_m, "propulsion.diameter_m"))
        self.pitch_m = float(require_positive(pitch_m, "propulsion.pitch_m"))
        self.static_thrust_n = float(require_positive(static_thrust_n, "propulsion.static_thrust_n"))
        self.eta_p_nom = float(require_positive(eta_p_nom, "propulsion.eta_p"))
        self.rpm_nominal = float(require_positive(rpm_nominal, "propulsion.rpm_nominal"))
        self.eta_em = float(require_positive(eta_em, "propulsion.eta_em"))

        self._j_pchip_ct: PchipInterpolator | None = None
        self._j_pchip_cp: PchipInterpolator | None = None
        self._j_pchip_eta: PchipInterpolator | None = None
        self._j_bounds: tuple[float, float] = (0.0, 1.2)

        if csv_path is not None:
            self._load_csv(Path(csv_path))

    def _load_csv(self, path: Path) -> None:
        if not path.exists():
            raise PhysicsValidationError(f"Propeller CSV not found: '{path}'")
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None:
                raise PhysicsValidationError(f"Empty propeller CSV: '{path}'")
            cols_lower = {name.strip().lower(): name for name in reader.fieldnames}
            rows = list(reader)

        if len(rows) < 2:
            raise PhysicsValidationError(f"Propeller CSV '{path}' must have >= 2 rows")

        if {"j", "ct", "cp", "eta_p"} <= set(cols_lower):
            j_raw = np.asarray([float(r[cols_lower["j"]]) for r in rows], dtype=np.float64)
            ct_raw = np.asarray([float(r[cols_lower["ct"]]) for r in rows], dtype=np.float64)
            cp_raw = np.asarray([float(r[cols_lower["cp"]]) for r in rows], dtype=np.float64)
            eta_raw = np.asarray([float(r[cols_lower["eta_p"]]) for r in rows], dtype=np.float64)
        elif {"rpm", "airspeed_ms", "thrust_n", "current_a", "voltage_v"} <= set(cols_lower):
            rpm = np.asarray([float(r[cols_lower["rpm"]]) for r in rows], dtype=np.float64)
            v = np.asarray([float(r[cols_lower["airspeed_ms"]]) for r in rows], dtype=np.float64)
            thrust = np.asarray([float(r[cols_lower["thrust_n"]]) for r in rows], dtype=np.float64)
            curr = np.asarray([float(r[cols_lower["current_a"]]) for r in rows], dtype=np.float64)
            volt = np.asarray([float(r[cols_lower["voltage_v"]]) for r in rows], dtype=np.float64)
            if bool(np.any(rpm <= 0.0)) or bool(np.any(v < 0.0)) or bool(np.any(volt <= 0.0)):
                raise PhysicsValidationError(f"Invalid thrust-stand values in '{path}'")
            n_rps = rpm / 60.0
            d = self.diameter_m
            j_raw = v / (n_rps * d)
            ct_raw = thrust / (L0_RHO_25C * (n_rps**2) * (d**4))
            p_shaft = curr * volt * self.eta_em
            if bool(np.any(p_shaft <= 0.0)):
                raise PhysicsValidationError(f"Non-positive shaft power in '{path}'")
            cp_raw = p_shaft / (L0_RHO_25C * (n_rps**3) * (d**5))
            eta_raw = np.where(v > 0.0, (thrust * v) / p_shaft, 0.0)
        else:
            raise PhysicsValidationError(
                f"Propeller CSV '{path}' must provide either (J, CT, CP, eta_p) or "
                "(rpm, airspeed_ms, thrust_n, current_a, voltage_v)"
            )

        order = np.argsort(j_raw)
        j_arr = j_raw[order]
        ct_arr = ct_raw[order]
        cp_arr = cp_raw[order]
        eta_arr = eta_raw[order]
        self._j_pchip_ct = PchipInterpolator(j_arr, ct_arr, extrapolate=True)
        self._j_pchip_cp = PchipInterpolator(j_arr, cp_arr, extrapolate=True)
        self._j_pchip_eta = PchipInterpolator(j_arr, eta_arr, extrapolate=True)
        self._j_bounds = (float(j_arr[0]), float(j_arr[-1]))

    def eval_thrust_power(
        self,
        airspeed_ms: float | np.ndarray,
        rpm: float | np.ndarray | None = None,
        rho_kg_m3: float | np.ndarray = L0_RHO_25C,
    ) -> dict[str, Any]:
        """Evaluate J, CT, CP, eta_p, thrust_n, and shaft_power_w."""
        rpm_val = self.rpm_nominal if rpm is None else rpm
        scalar = is_scalar_value(airspeed_ms) and is_scalar_value(rpm_val) and is_scalar_value(rho_kg_m3)

        v = require_nonneg(airspeed_ms, "airspeed_ms")
        rpm_arr = require_positive(rpm_val, "rpm")
        rho = require_positive(rho_kg_m3, "rho_kg_m3")

        n_rps = rpm_arr / 60.0
        d = self.diameter_m
        j = v / (n_rps * d)

        if self._j_pchip_ct is not None and self._j_pchip_cp is not None and self._j_pchip_eta is not None:
            ct = np.asarray(self._j_pchip_ct(j), dtype=np.float64)
            cp = np.asarray(self._j_pchip_cp(j), dtype=np.float64)
            eta_p = np.asarray(self._j_pchip_eta(j), dtype=np.float64)
        else:
            j0 = 1.15 * (self.pitch_m / d)
            j_peak = 0.72 * j0
            n0 = self.rpm_nominal / 60.0
            ct0 = self.static_thrust_n / (L0_RHO_25C * (n0**2) * (d**4))
            in_range = (j >= 0.0) & (j <= j0)
            ct = np.where(in_range, ct0 * (1.0 - np.power(np.clip(j / j0, 0.0, 1.0), 1.6)), 0.0)
            eta_p = _analytical_eta_p(j, j0, j_peak, self.eta_p_nom)
            # Static CP0 via FM = 0.65 -> CP0 = CT0^(3/2) / (FM * sqrt(pi/2))
            cp0 = (ct0**1.5) / (0.65 * math.sqrt(math.pi / 2.0))
            cp = np.where(j > 1e-4, np.where(eta_p > 1e-6, j * ct / np.maximum(eta_p, 1e-6), cp0), cp0)

        thrust_n = ct * rho * (n_rps**2) * (d**4)
        power_shaft_w = cp * rho * (n_rps**3) * (d**5)
        if self._j_pchip_ct is not None:
            lo, hi = self._j_bounds
            mask = (j < lo) | (j > hi)
            warnings = []
            if bool(np.any(mask)):
                bad = j[mask]
                dist_lo = np.maximum(0.0, lo - bad)
                dist_hi = np.maximum(0.0, bad - hi)
                rep = float(bad[int(np.argmax(np.maximum(dist_lo, dist_hi)))])
                warnings.append(
                    ExtrapolationWarning(
                        code="EXTRAPOLATION_WARN",
                        message=(
                            f"[Brandt_Selig_2011_P01 | ThrustStand CSV] advance_ratio={rep:.6g} "
                            f"outside CSV bounds [{lo}, {hi}]"
                        ),
                        subsystem="propulsion",
                        parameter="advance_ratio",
                        value=rep,
                        bounds=self._j_bounds,
                        bibkey="Brandt_Selig_2011_P01",
                    )
                )
        else:
            warnings = check_equation_bounds("L1_PROP_J_CURVE", {"advance_ratio": j}, subsystem="propulsion")

        return {
            "advance_ratio_j": maybe_scalar(j, scalar),
            "ct": maybe_scalar(ct, scalar),
            "cp": maybe_scalar(cp, scalar),
            "eta_p": maybe_scalar(eta_p, scalar),
            "thrust_n": maybe_scalar(thrust_n, scalar),
            "power_shaft_w": maybe_scalar(power_shaft_w, scalar),
            "warnings": warnings,
        }


def compute_takeoff_roll(
    *,
    w_act_kg: float | np.ndarray,
    s_w_m2: float | np.ndarray,
    span_m: float | np.ndarray,
    aspect_ratio: float | np.ndarray,
    oswald_e: float | np.ndarray,
    cl_max_eff: float | np.ndarray,
    cd0: float | np.ndarray,
    v_lof_ms: float | np.ndarray,
    thrust_to_n: float | np.ndarray,
    mu_roll: float | np.ndarray,
    z_cg_m: float | np.ndarray,
    rho_kg_m3: float | np.ndarray,
    fidelity: FidelityLevel = "L1",
    raise_on_unachievable: bool = True,
) -> float | np.ndarray:
    """Compute takeoff ground roll distance S_g (L0 or L1 with ground-effect drag)."""
    scalar = is_scalar_value(w_act_kg) and is_scalar_value(thrust_to_n) and is_scalar_value(mu_roll)
    w = require_positive(w_act_kg, "w_act_kg")
    sw = require_positive(s_w_m2, "s_w_m2")
    b = require_positive(span_m, "span_m")
    ar = require_positive(aspect_ratio, "aspect_ratio")
    e = require_positive(oswald_e, "oswald_e")
    clm = require_positive(cl_max_eff, "cl_max_eff")
    c_d0 = require_nonneg(cd0, "cd0")
    vlof = require_positive(v_lof_ms, "v_lof_ms")
    t_eff = (
        as_float64(thrust_to_n, "thrust_to_n")
        if not raise_on_unachievable
        else require_positive(thrust_to_n, "thrust_to_n")
    )
    mu = require_nonneg(mu_roll, "mu_roll")
    zcg = require_positive(z_cg_m, "z_cg_m")
    rho = require_positive(rho_kg_m3, "rho_kg_m3")

    weight_n = w * G0_MS2
    if fidelity == "L0":
        cd_to = c_d0 + 0.02
    else:
        ratio = 16.0 * zcg / b
        phi_ge = (ratio**2) / (1.0 + ratio**2)
        cl_to = 0.7 * clm
        cd_to = c_d0 + phi_ge * (cl_to**2) / (math.pi * ar * e)

    drag_07 = 0.5 * rho * ((0.7 * vlof) ** 2) * sw * cd_to
    net_force = t_eff - (drag_07 + mu * weight_n)
    unachievable = (t_eff <= 0.0) | (net_force <= 0.0)
    if bool(np.any(unachievable)) and raise_on_unachievable:
        raise PhysicsDomainError("Takeoff net accelerating force <= 0; aircraft cannot reach V_LOF")

    safe_net = np.where(unachievable, 1.0, net_force)
    s_g = np.where(
        unachievable,
        9999.0,
        (1.44 * (weight_n**2)) / (G0_MS2 * rho * sw * clm * safe_net),
    )
    return maybe_scalar(s_g, scalar)


def compute_propulsion_batch(
    *,
    w_act_kg: float | np.ndarray,
    mtow_des_kg: float | np.ndarray,
    drag_cruise_n: float | np.ndarray,
    cd0: float | np.ndarray,
    s_w_m2: float | np.ndarray,
    span_m: float | np.ndarray,
    aspect_ratio: float | np.ndarray,
    oswald_e: float | np.ndarray,
    cl_max_eff: float | np.ndarray,
    v_cruise_ms: float | np.ndarray,
    v_lof_ms: float | np.ndarray,
    rho_kg_m3: float | np.ndarray,
    diameter_m: float,
    pitch_m: float,
    eta_p_nom: float | np.ndarray,
    eta_em: float | np.ndarray,
    static_thrust_n: float | np.ndarray,
    rpm_nominal: float,
    avionics_power_w: float | np.ndarray,
    servo_stall_power_w: float | np.ndarray,
    go_around_thrust_factor: float,
    mu_asphalt: float,
    mu_grass: float,
    z_cg_m: float,
    capacity_ah: float | np.ndarray,
    nominal_voltage_v: float | np.ndarray,
    v0_v: float | np.ndarray,
    k1_v_per_ah: float | np.ndarray,
    v_cutoff_v: float | np.ndarray,
    dcir_ohm: float | np.ndarray,
    peukert_n: float | np.ndarray,
    peukert_rt_h: float,
    dod: float | np.ndarray,
    go_around_ocv_v: float,
    n_motors: int = 1,
    fidelity: FidelityLevel = "L1",
    raise_on_collapse: bool = True,
    prop_plugin: PropulsionPlugin | None = None,
) -> dict[str, Any]:
    """Vectorized propulsion + battery mission performance kernel."""
    if isinstance(n_motors, bool) or not isinstance(n_motors, Integral) or int(n_motors) < 1:
        raise PhysicsValidationError(f"n_motors must be an integer >= 1, got {n_motors!r}")
    n_mot = int(n_motors)

    scalar = all(
        is_scalar_value(v)
        for v in (
            w_act_kg,
            mtow_des_kg,
            drag_cruise_n,
            cd0,
            s_w_m2,
            span_m,
            aspect_ratio,
            oswald_e,
            cl_max_eff,
            v_cruise_ms,
            v_lof_ms,
            rho_kg_m3,
            eta_p_nom,
            eta_em,
            static_thrust_n,
            avionics_power_w,
            servo_stall_power_w,
            capacity_ah,
            nominal_voltage_v,
            v0_v,
            k1_v_per_ah,
            v_cutoff_v,
            dcir_ohm,
            peukert_n,
            dod,
        )
    )

    v_cr = require_positive(v_cruise_ms, "v_cruise_ms")
    d_cr = require_positive(drag_cruise_n, "drag_cruise_n")
    ep_nom = require_positive(eta_p_nom, "eta_p_nom")
    eem = require_positive(eta_em, "eta_em")
    p_av = require_nonneg(avionics_power_w, "avionics_power_w")
    t0 = require_positive(static_thrust_n, "static_thrust_n")
    v_lof = require_positive(v_lof_ms, "v_lof_ms")
    rho = require_positive(rho_kg_m3, "rho_kg_m3")

    warnings: list[Any] = []
    if fidelity != "L0":
        warnings.extend(
            check_equation_bounds(
                "L1_MULTI_MOTOR_COUPLED",
                {"n_motors": float(n_mot)},
                subsystem="propulsion",
            )
        )
    if fidelity == "L0":
        eta_p_cr = ep_nom
        eta_tot_cr = eta_p_cr * eem
        n_rps = rpm_nominal / 60.0
        j_cr = v_cr / (n_rps * diameter_m)
        thrust_cr_each = 0.65 * t0
        thrust_to_each = 0.82 * t0
        thrust_cr = n_mot * thrust_cr_each
        thrust_to = n_mot * thrust_to_each
    else:
        if prop_plugin is not None:
            base_eta_p = getattr(prop_plugin, "eta_p_nom", 1.0)
            cr_eval = prop_plugin.eval_thrust_power(v_cr, rpm_nominal, rho)
            to_eval = prop_plugin.eval_thrust_power(0.7 * v_lof, rpm_nominal, rho)
            j_cr = as_float64(cr_eval["advance_ratio_j"], "advance_ratio_j")
            eta_p_raw = as_float64(cr_eval["eta_p"], "eta_p")
            if bool(np.any(eta_p_raw <= 0.0)):
                if raise_on_collapse:
                    raise PhysicsDomainError("Propeller efficiency eta_p <= 0 at cruise advance ratio")
                eta_p_raw = np.where(eta_p_raw <= 0.0, 1e-4, eta_p_raw)
            eta_p_cr = eta_p_raw * (ep_nom / base_eta_p)
            eta_tot_cr = eta_p_cr * eem
            thrust_cr_each = as_float64(cr_eval["thrust_n"], "thrust_cruise_n")
            thrust_to_each = as_float64(to_eval["thrust_n"], "thrust_takeoff_n")
            thrust_cr = n_mot * thrust_cr_each
            thrust_to = n_mot * thrust_to_each
            warnings.extend(cr_eval.get("warnings", []))
            warnings.extend(to_eval.get("warnings", []))
        else:
            d_prop = float(require_positive(diameter_m, "diameter_m"))
            p_prop = float(require_positive(pitch_m, "pitch_m"))
            n_rps = float(require_positive(rpm_nominal, "rpm_nominal")) / 60.0
            j_cr = v_cr / (n_rps * d_prop)
            j_to = (0.7 * v_lof) / (n_rps * d_prop)
            j0 = 1.15 * (p_prop / d_prop)
            j_peak = 0.72 * j0
            ct0 = t0 / (L0_RHO_25C * (n_rps**2) * (d_prop**4))

            ct_cr = np.where(
                (j_cr >= 0.0) & (j_cr <= j0),
                ct0 * (1.0 - np.power(np.clip(j_cr / j0, 0.0, 1.0), 1.6)),
                0.0,
            )
            ct_to = np.where(
                (j_to >= 0.0) & (j_to <= j0),
                ct0 * (1.0 - np.power(np.clip(j_to / j0, 0.0, 1.0), 1.6)),
                0.0,
            )
            eta_p_cr = _analytical_eta_p(j_cr, j0, j_peak, ep_nom)
            if bool(np.any(eta_p_cr <= 0.0)):
                if raise_on_collapse:
                    raise PhysicsDomainError("Propeller efficiency eta_p <= 0 at cruise advance ratio")
                eta_p_cr = np.where(eta_p_cr <= 0.0, 1e-4, eta_p_cr)
            eta_tot_cr = eta_p_cr * eem
            thrust_cr_each = ct_cr * rho * (n_rps**2) * (d_prop**4)
            thrust_to_each = ct_to * rho * (n_rps**2) * (d_prop**4)
            thrust_cr = n_mot * thrust_cr_each
            thrust_to = n_mot * thrust_to_each
            warnings.extend(
                check_equation_bounds("L1_PROP_J_CURVE", {"advance_ratio": j_cr}, subsystem="propulsion")
            )

    p_el_cr = (d_cr * v_cr) / eta_tot_cr + p_av
    i_cr, coll_cr = solve_dcir_current(
        nominal_voltage_v, dcir_ohm, p_el_cr, raise_on_collapse=raise_on_collapse
    )

    if fidelity == "L0":
        i_cr_arr = np.asarray(i_cr, dtype=np.float64)
        coll_cr_arr = np.asarray(coll_cr, dtype=bool)
        bad_cr = coll_cr_arr | (~np.isfinite(i_cr_arr)) | (i_cr_arr <= 0.0)
        safe_i_cr = np.where(bad_cr, 1.0, i_cr_arr)
        t_real_min = traub_closed_form_endurance_min(
            capacity_ah=capacity_ah,
            current_a=safe_i_cr,
            peukert_n=peukert_n,
            peukert_rt_h=peukert_rt_h,
            dod=dod,
        )
        t_real_min = np.where(bad_cr, np.nan, np.asarray(t_real_min, dtype=np.float64))
        v_collapse = coll_cr_arr
    else:
        step_res = traub_coupled_stepping(
            v0_v=v0_v,
            k1_v_per_ah=k1_v_per_ah,
            v_cutoff_v=v_cutoff_v,
            r_dcir_ohm=dcir_ohm,
            p_req_w=p_el_cr,
            capacity_ah=capacity_ah,
            peukert_n=peukert_n,
            peukert_rt_h=peukert_rt_h,
            dod=dod,
            dt_s=1.0,
            raise_on_collapse=raise_on_collapse,
            allow_all_collapse=not raise_on_collapse,
        )
        t_real_min = step_res["t_real_min"]
        v_collapse = np.asarray(step_res["voltage_collapse"], dtype=bool) | np.asarray(coll_cr, dtype=bool)
        warnings.extend(step_res["warnings"])

    t_real_arr = np.asarray(t_real_min, dtype=np.float64)
    t_field_min = 0.75 * t_real_arr
    r_real_km = t_real_arr * 60.0 * v_cr / 1000.0

    # Go-around peak power & DCIR sag current
    p_pk = (n_mot * t0 * v_cr * go_around_thrust_factor) / eta_tot_cr + p_av + servo_stall_power_w
    i_sag_pk, coll_sag = solve_dcir_current(
        go_around_ocv_v, dcir_ohm, p_pk, raise_on_collapse=raise_on_collapse
    )
    v_collapse = v_collapse | np.asarray(coll_sag, dtype=bool)
    i_sag_arr = np.asarray(i_sag_pk, dtype=np.float64)
    if n_mot == 1:
        esc_min_a = np.ceil((1.25 * i_sag_arr) / 5.0) * 5.0
    else:
        v_term_sag = np.maximum(
            as_float64(v_cutoff_v, "v_cutoff_v"),
            as_float64(go_around_ocv_v, "go_around_ocv_v") - i_sag_arr * as_float64(dcir_ohm, "dcir_ohm"),
        )
        p_motor_pk = (t0 * v_cr * go_around_thrust_factor) / eta_tot_cr
        i_motor_sag_pk = p_motor_pk / v_term_sag
        esc_min_a = np.ceil((1.25 * i_motor_sag_pk) / 5.0) * 5.0

    s_g_asph = compute_takeoff_roll(
        w_act_kg=w_act_kg,
        s_w_m2=s_w_m2,
        span_m=span_m,
        aspect_ratio=aspect_ratio,
        oswald_e=oswald_e,
        cl_max_eff=cl_max_eff,
        cd0=cd0,
        v_lof_ms=v_lof,
        thrust_to_n=thrust_to,
        mu_roll=mu_asphalt,
        z_cg_m=z_cg_m,
        rho_kg_m3=rho,
        fidelity=fidelity,
        raise_on_unachievable=raise_on_collapse,
    )
    s_g_grass = compute_takeoff_roll(
        w_act_kg=w_act_kg,
        s_w_m2=s_w_m2,
        span_m=span_m,
        aspect_ratio=aspect_ratio,
        oswald_e=oswald_e,
        cl_max_eff=cl_max_eff,
        cd0=cd0,
        v_lof_ms=v_lof,
        thrust_to_n=thrust_to,
        mu_roll=mu_grass,
        z_cg_m=z_cg_m,
        rho_kg_m3=rho,
        fidelity=fidelity,
        raise_on_unachievable=raise_on_collapse,
    )

    # Climb rate S0 at MTOW_des
    w_des = require_positive(mtow_des_kg, "mtow_des_kg")
    q_cr = 0.5 * rho * (v_cr**2)
    cl_des = (w_des * G0_MS2) / (q_cr * require_positive(s_w_m2, "s_w_m2"))
    cd_des = require_nonneg(cd0, "cd0") + (cl_des**2) / (math.pi * require_positive(aspect_ratio, "aspect_ratio") * require_positive(oswald_e, "oswald_e"))
    drag_des = q_cr * require_positive(s_w_m2, "s_w_m2") * cd_des
    roc_s0 = (thrust_cr - drag_des) * v_cr / (w_des * G0_MS2)
    oei_thrust_margin: float | np.ndarray | None
    if n_mot >= 2:
        oei_margin_arr = ((n_mot - 1) * np.asarray(thrust_cr_each, dtype=np.float64)) / d_cr
        oei_thrust_margin = maybe_scalar(oei_margin_arr, scalar)
    else:
        oei_thrust_margin = None

    return {
        "n_motors": n_mot,
        "oei_thrust_margin": oei_thrust_margin,
        "eta_p_cruise": maybe_scalar(np.asarray(eta_p_cr, dtype=np.float64), scalar),
        "eta_tot_cruise": maybe_scalar(np.asarray(eta_tot_cr, dtype=np.float64), scalar),
        "advance_ratio_j": maybe_scalar(np.asarray(j_cr, dtype=np.float64), scalar),
        "thrust_cruise_n": maybe_scalar(np.asarray(thrust_cr, dtype=np.float64), scalar),
        "thrust_takeoff_n": maybe_scalar(np.asarray(thrust_to, dtype=np.float64), scalar),
        "p_el_cruise_w": maybe_scalar(np.asarray(p_el_cr, dtype=np.float64), scalar),
        "i_cruise_a": maybe_scalar(np.asarray(i_cr, dtype=np.float64), scalar),
        "i_sag_pk_a": maybe_scalar(i_sag_arr, scalar),
        "esc_min_a": maybe_scalar(esc_min_a, scalar),
        "t_real_min": maybe_scalar(t_real_arr, scalar),
        "t_field_min": maybe_scalar(t_field_min, scalar),
        "r_real_km": maybe_scalar(r_real_km, scalar),
        "s_g_asph_m": maybe_scalar(np.asarray(s_g_asph, dtype=np.float64), scalar),
        "s_g_grass_m": maybe_scalar(np.asarray(s_g_grass, dtype=np.float64), scalar),
        "roc_s0_ms": maybe_scalar(np.asarray(roc_s0, dtype=np.float64), scalar),
        "voltage_collapse": bool(v_collapse) if scalar else np.asarray(v_collapse, dtype=bool),
        "warnings": warnings,
    }


def compute_propulsion(
    spec: AircraftSpec,
    atm: dict[str, Any],
    geom: dict[str, Any],
    mass_cg: dict[str, float],
    aero: dict[str, Any],
    fidelity: FidelityLevel = "L1",
    raise_on_collapse: bool = True,
    prop_plugin: PropulsionPlugin | None = None,
) -> dict[str, Any]:
    """High-level propulsion + battery wrapper for AircraftSpec."""
    v0_v = spec.battery.V_0_v if spec.battery.V_0_v is not None else spec.battery.nominal_voltage_v
    if spec.battery.k_1_v_per_ah is not None:
        k1 = spec.battery.k_1_v_per_ah
    else:
        k1 = 0.0 if fidelity == "L0" else 0.30

    plugin = prop_plugin
    if plugin is None and spec.propulsion.thrust_stand_csv and fidelity != "L0":
        plugin = PropellerJCurve(
            diameter_m=spec.propulsion.diameter_m,
            pitch_m=spec.propulsion.pitch_m,
            static_thrust_n=spec.propulsion.static_thrust_n,
            eta_p_nom=spec.propulsion.eta_p,
            rpm_nominal=spec.propulsion.rpm_nominal,
            csv_path=spec.propulsion.thrust_stand_csv,
            eta_em=spec.propulsion.eta_em,
        )

    return compute_propulsion_batch(
        w_act_kg=mass_cg["w_act_kg"],
        mtow_des_kg=mass_cg["mtow_des_kg"],
        drag_cruise_n=aero["drag_cruise_n"],
        cd0=aero["cd0"],
        s_w_m2=geom["s_w"],
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        oswald_e=aero["oswald_e"],
        cl_max_eff=aero["cl_max_eff"],
        v_cruise_ms=spec.mission.v_cruise_ms,
        v_lof_ms=aero["v_lof_ms"],
        rho_kg_m3=atm["rho"],
        diameter_m=spec.propulsion.diameter_m,
        pitch_m=spec.propulsion.pitch_m,
        eta_p_nom=spec.propulsion.eta_p,
        eta_em=spec.propulsion.eta_em,
        static_thrust_n=spec.propulsion.static_thrust_n,
        rpm_nominal=spec.propulsion.rpm_nominal,
        avionics_power_w=spec.propulsion.avionics_power_w,
        servo_stall_power_w=spec.propulsion.servo_stall_power_w,
        go_around_thrust_factor=spec.propulsion.go_around_thrust_factor,
        mu_asphalt=spec.gear.mu_asphalt,
        mu_grass=spec.gear.mu_grass,
        z_cg_m=spec.gear.z_cg_m,
        capacity_ah=spec.battery.capacity_ah,
        nominal_voltage_v=spec.battery.nominal_voltage_v,
        v0_v=v0_v,
        k1_v_per_ah=k1,
        v_cutoff_v=spec.battery.V_cutoff_v,
        dcir_ohm=spec.battery.dcir_ohm,
        peukert_n=spec.battery.peukert_n,
        peukert_rt_h=spec.battery.peukert_rt_h,
        dod=spec.battery.dod,
        go_around_ocv_v=spec.battery.go_around_ocv_v,
        n_motors=spec.propulsion.n_motors,
        fidelity=fidelity,
        raise_on_collapse=raise_on_collapse,
        prop_plugin=plugin,
    )
