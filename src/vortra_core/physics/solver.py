"""Multi-fidelity physics orchestrator, FidelityProvider, batch solver, and delta audit."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

import numpy as np

from vortra_core.exceptions import (
    CalibrationDriftWarning,
    MissingFidelityDataError,
    PhysicsDomainError,
    PhysicsValidationError,
    PhysicsWarning,
)

if TYPE_CHECKING:
    from vortra_core.calibration.store import CalibrationStore
from vortra_core.physics.aerodynamics import compute_aerodynamics, compute_aerodynamics_batch
from vortra_core.physics.atmosphere import G0_MS2, as_float64, compute_atmosphere
from vortra_core.physics.geometry import (
    compute_geometry,
    compute_mass_cg,
    compute_tube_section,
    compute_wing_mass_kg,
)
from vortra_core.physics.loads import compute_astm_gust_vn, compute_loads
from vortra_core.physics.propulsion import compute_propulsion, compute_propulsion_batch
from vortra_core.physics.stability import compute_stability, compute_stability_batch
from vortra_core.physics.structures import compute_structures, compute_structures_batch
from vortra_core.rag.registry import get_registry
from vortra_core.schema.aircraft import AircraftSpec, CaliberMode, FidelityLevel, ProvenanceTier
from vortra_core.schema.redlines import RedlineReport, evaluate_redlines
from vortra_core.schema.results import (
    AerodynamicsResult,
    AtmosphereResult,
    DualCaliberBundle,
    GeometryResult,
    GustEnvelopePoint,
    LoadsResult,
    MassCGResult,
    PropulsionBatteryResult,
    ProvenanceRecord,
    SchrenkResult,
    SolveBundle,
    StabilityResult,
    StructuresResult,
)

SUBSYSTEMS = ("aerodynamics", "stability", "propulsion", "structures", "cardboard", "joints")


class FidelityProvider(Protocol):
    """Protocol for supplying L2 (VLM/wind-tunnel/CAE) and L3 (test/k_cal) datasets."""

    def has_l2_data(self, subsystem: str, spec: AircraftSpec) -> bool: ...
    def has_l3_data(self, subsystem: str, spec: AircraftSpec) -> bool: ...
    def get_l2_payload(self, subsystem: str, spec: AircraftSpec) -> Any: ...
    def get_l3_overrides(self, subsystem: str, spec: AircraftSpec) -> dict[str, float]: ...
    def get_k_cal_map(self, subsystem: str, spec: AircraftSpec) -> dict[str, float]: ...


class DefaultFidelityProvider:
    """Default provider inspecting spec.fidelity.l2_data_paths / l3_overrides / k_cal_overrides."""

    def has_l2_data(self, subsystem: str, spec: AircraftSpec) -> bool:
        if subsystem in spec.fidelity.l2_data_paths:
            path_str = spec.fidelity.l2_data_paths[subsystem]
            return bool(path_str) and Path(path_str).exists()
        if subsystem == "propulsion" and spec.propulsion.thrust_stand_csv:
            return Path(spec.propulsion.thrust_stand_csv).exists()
        return False

    def has_l3_data(self, subsystem: str, spec: AircraftSpec) -> bool:
        prefix = f"{subsystem}."
        has_ovr = any(k.startswith(prefix) for k in spec.fidelity.l3_overrides)
        has_kcal = any(k.startswith(prefix) for k in spec.fidelity.k_cal_overrides)
        return has_ovr or has_kcal

    def get_l2_payload(self, subsystem: str, spec: AircraftSpec) -> Any:
        if not self.has_l2_data(subsystem, spec):
            raise MissingFidelityDataError(
                f"Subsystem '{subsystem}' requested L2 fidelity without loaded L2 data"
            )
        if subsystem in spec.fidelity.l2_data_paths:
            return spec.fidelity.l2_data_paths[subsystem]
        return spec.propulsion.thrust_stand_csv

    def get_l3_overrides(self, subsystem: str, spec: AircraftSpec) -> dict[str, float]:
        prefix = f"{subsystem}."
        return {
            k[len(prefix) :]: v
            for k, v in spec.fidelity.l3_overrides.items()
            if k.startswith(prefix)
        }

    def get_k_cal_map(self, subsystem: str, spec: AircraftSpec) -> dict[str, float]:
        prefix = f"{subsystem}."
        return {
            k[len(prefix) :]: v
            for k, v in spec.fidelity.k_cal_overrides.items()
            if k.startswith(prefix)
        }


_KPI_SUBSYSTEM_HINT: dict[str, str] = {
    "cl_max_eff": "aerodynamics",
    "v_stall_ms": "aerodynamics",
    "cd0": "aerodynamics",
    "cd_cruise": "aerodynamics",
    "l_over_d": "aerodynamics",
    "oswald_e": "aerodynamics",
    "x_np_mac": "stability",
    "sm_c1": "stability",
    "sm_c3": "stability",
    "c_n_beta": "stability",
    "c_mq": "stability",
    "eta_p_cruise": "propulsion",
    "eta_tot_cruise": "propulsion",
    "thrust_cruise_n": "propulsion",
    "thrust_takeoff_n": "propulsion",
    "p_el_cruise_w": "propulsion",
    "t_real_min": "propulsion",
    "s_g_asph_m": "propulsion",
    "sf_spar": "structures",
    "sf_buck": "structures",
    "theta_boom_deg": "structures",
    "sf_boom": "structures",
    "sf_skin_80": "cardboard",
    "sf_skin_90": "cardboard",
    "sf_skin_env": "cardboard",
    "sf_skin_rigid": "structures",
    "k_hum_80": "cardboard",
    "k_hum_90": "cardboard",
    "sf_joints": "joints",
    "sf_bear": "joints",
    "sf_petg_xy": "joints",
}


class CalibrationFidelityProvider(DefaultFidelityProvider):
    """FidelityProvider backed by an append-only CalibrationStore + spec L2/L3 overrides."""

    def __init__(
        self,
        store: CalibrationStore | None = None,
        config_id: str | None = None,
    ) -> None:
        self.store = store
        self.config_id = config_id

    def _resolve_config_id(self, spec: AircraftSpec) -> str:
        return self.config_id or spec.name

    def _store_k_cal_for_subsystem(self, subsystem: str, spec: AircraftSpec) -> dict[str, float]:
        if self.store is None:
            return {}
        cfg_id = self._resolve_config_id(spec)
        out = self.store.get_k_cal_map(cfg_id, subsystem=subsystem)
        # Also pick up entries logged with empty subsystem when kpi maps to this subsystem
        for entry in self.store.list_entries(config_id=cfg_id, subsystem=""):
            kpi_name = entry.kpi.strip()
            if kpi_name and _KPI_SUBSYSTEM_HINT.get(kpi_name) == subsystem and entry.k_cal is not None:
                out.setdefault(kpi_name, float(entry.k_cal))
        return out

    def has_l3_data(self, subsystem: str, spec: AircraftSpec) -> bool:
        if super().has_l3_data(subsystem, spec):
            return True
        if self.store is None:
            return False
        return len(self._store_k_cal_for_subsystem(subsystem, spec)) > 0

    def get_k_cal_map(self, subsystem: str, spec: AircraftSpec) -> dict[str, float]:
        merged = self._store_k_cal_for_subsystem(subsystem, spec)
        merged.update(super().get_k_cal_map(subsystem, spec))
        return merged


class _MeasuredPropPluginAdapter:
    """Adapter ensuring compute_propulsion_batch preserves measured eta_p from ThrustStandDataset."""

    def __init__(self, dataset: Any, eta_p_nom_target: float) -> None:
        self._dataset = dataset
        self.eta_p_nom = float(eta_p_nom_target)

    def eval_thrust_power(
        self,
        airspeed_ms: float | np.ndarray,
        rpm: float | np.ndarray | None = None,
        rho_kg_m3: float | np.ndarray = 1.184,
    ) -> dict[str, Any]:
        return self._dataset.eval_thrust_power(airspeed_ms=airspeed_ms, rpm=rpm, rho_kg_m3=rho_kg_m3)


def _load_l2_cae_kv_csv(csv_path: str | Path) -> dict[str, float]:
    """Load simple L2 CAE/coupon CSV (kpi,value or header row) with strict validation."""
    import csv

    p = Path(csv_path)
    if not p.exists():
        raise PhysicsValidationError(f"L2 CAE dataset not found: '{p}'")
    raw = p.read_text(encoding="utf-8-sig").strip()
    if not raw:
        raise PhysicsValidationError(f"L2 CAE dataset is empty: '{p}'")
    with p.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise PhysicsValidationError(f"L2 CAE dataset has no data rows: '{p}'")
    out: dict[str, float] = {}
    if "kpi" in rows[0] and "value" in rows[0]:
        for r in rows:
            k = (r["kpi"] or "").strip()
            val = float(r["value"])
            if not k or not math.isfinite(val):
                raise PhysicsValidationError(f"Invalid L2 CAE row in '{p}': {r}")
            out[k] = val
    else:
        for k, v in rows[0].items():
            if k is None or v is None or str(v).strip() == "":
                continue
            val = float(v)
            if not math.isfinite(val):
                raise PhysicsValidationError(f"Non-finite L2 CAE value for '{k}' in '{p}'")
            out[k.strip()] = val
    if not out:
        raise PhysicsValidationError(f"L2 CAE dataset '{p}' yielded no numeric values")
    return out


def _validate_fidelity_data(
    fidelity_map: dict[str, FidelityLevel],
    spec: AircraftSpec,
    provider: FidelityProvider,
) -> None:
    for sub, lvl in fidelity_map.items():
        if lvl == "L2" and not provider.has_l2_data(sub, spec):
            raise MissingFidelityDataError(
                f"Subsystem '{sub}' set to L2, but no L2 dataset is loaded for '{spec.name}'"
            )
        if lvl == "L3" and not provider.has_l3_data(sub, spec):
            raise MissingFidelityDataError(
                f"Subsystem '{sub}' set to L3, but no L3 Gate 3 override or k_cal entry is loaded"
            )


def _apply_kcal(
    values: dict[str, Any],
    k_cal_map: dict[str, float],
    subsystem: str,
    fidelity: FidelityLevel,
    warnings: list[PhysicsWarning],
) -> dict[str, float]:
    applied: dict[str, float] = {}
    if fidelity == "L0":
        # L0 Golden Master bypasses k_cal multipliers
        return applied
    for kpi, k_cal in k_cal_map.items():
        if kpi in values and isinstance(values[kpi], (int, float)):
            values[kpi] = float(values[kpi]) * float(k_cal)
            applied[kpi] = float(k_cal)
            if abs(float(k_cal) - 1.0) > 0.15:
                warnings.append(
                    CalibrationDriftWarning(
                        code="CALIBRATION_DRIFT_WARN",
                        message=f"{subsystem}.{kpi} k_cal={k_cal:.4f} deviates >15% from 1.0",
                        subsystem=subsystem,
                        parameter=kpi,
                        value=float(k_cal),
                        bounds=(0.85, 1.15),
                    )
                )
    return applied


def _build_provenance(
    fidelity_map: dict[str, FidelityLevel],
    k_cal_applied: dict[str, dict[str, float]],
) -> list[ProvenanceRecord]:
    reg = get_registry()
    records: list[ProvenanceRecord] = []
    for sub in SUBSYSTEMS:
        lvl = fidelity_map[sub]
        metas = reg.by_subsystem(sub)
        if sub == "aerodynamics":
            metas = [*reg.by_subsystem("atmosphere"), *metas]
        if lvl == "L0":
            eq_ids = ["L0_WORKBOOK_COMPAT"]
            bibkeys = ["GoldenMaster_v10"]
        else:
            eq_ids = [m.eq_id for m in metas]
            bibkeys = [m.bibkey for m in metas]
        records.append(
            ProvenanceRecord(
                subsystem=sub,
                fidelity=lvl,
                eq_ids=eq_ids,
                bibkeys=bibkeys,
                k_cal_applied=k_cal_applied.get(sub, {}),
            )
        )
    return records


def _solve_single_core(
    spec: AircraftSpec,
    mode: FidelityLevel | None = None,
    caliber: Literal["limit", "bom"] = "limit",
    provider: FidelityProvider | None = None,
) -> SolveBundle:
    """Core single-caliber solver across all subsystems (without taint finite-diff pass)."""
    prov = provider or DefaultFidelityProvider()
    if mode is not None:
        fidelity_map: dict[str, FidelityLevel] = {sub: mode for sub in SUBSYSTEMS}
    else:
        fidelity_map = spec.fidelity.as_subsystem_dict()

    _validate_fidelity_data(fidelity_map, spec, prov)

    all_warnings: list[PhysicsWarning] = []
    applied_kcal: dict[str, dict[str, float]] = {}

    atm = compute_atmosphere(
        temperature_c=spec.mission.temperature_c,
        altitude_m=spec.mission.altitude_m,
        fidelity=fidelity_map["aerodynamics"],
    )
    all_warnings.extend(atm["warnings"])

    geom = compute_geometry(
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        taper_ratio=spec.wing.taper_ratio,
        ht_ratio=spec.wing.ht_ratio,
        tc_ratio=spec.airfoil.thickness_ratio,
        eff_mask_m=spec.wing.eff_mask_m,
        volume_h=spec.tail.volume_h,
        volume_v=spec.tail.volume_v,
        arm_h_m=spec.tail.arm_h_m,
        arm_v_m=spec.tail.arm_v_m,
        tail_type=spec.tail.tail_type,
        v_tail_dihedral_deg=spec.tail.v_tail_dihedral_deg,
        winglet_area_m2=spec.tail.winglet_area_m2,
    )
    all_warnings.extend(geom.get("warnings", []))

    mass_cg = compute_mass_cg(spec, geom, caliber=caliber)

    l2_cl_cd_override: tuple[np.ndarray, np.ndarray] | None = None
    aero_lvl = fidelity_map["aerodynamics"]
    if aero_lvl in ("L2", "L3") and prov.has_l2_data("aerodynamics", spec):
        from vortra_core.calibration.ingestors import ingest_flow5_polar, ingest_wind_tunnel_csv

        polar_path = prov.get_l2_payload("aerodynamics", spec)
        polar = (
            ingest_wind_tunnel_csv(polar_path)
            if aero_lvl == "L3"
            else ingest_flow5_polar(polar_path)
        )
        q_cr = 0.5 * float(atm["rho"]) * (spec.mission.v_cruise_ms**2)
        cl_cr_val = (mass_cg["w_act_kg"] * G0_MS2) / (q_cr * float(geom["s_w"]))
        polar_res = polar.lookup_by_cl(cl_cr_val)
        all_warnings.extend(polar_res["warnings"])
        l2_cl_cd_override = (
            np.asarray(cl_cr_val, dtype=np.float64),
            np.asarray(float(polar_res["cd"]), dtype=np.float64),
        )

    aero = compute_aerodynamics(
        spec=spec,
        atm=atm,
        geom=geom,
        mass_cg=mass_cg,
        fidelity=aero_lvl,
        l2_cl_cd_override=l2_cl_cd_override,
    )
    all_warnings.extend(aero["warnings"])
    if aero_lvl == "L3":
        v_stall_pre = float(aero["v_stall_ms"])
        aero_ovr = prov.get_l3_overrides("aerodynamics", spec)
        aero.update(aero_ovr)
        applied_kcal["aerodynamics"] = _apply_kcal(
            aero,
            prov.get_k_cal_map("aerodynamics", spec),
            "aerodynamics",
            aero_lvl,
            all_warnings,
        )
        k_aero = {**aero_ovr, **applied_kcal["aerodynamics"]}
        if "cd0" in k_aero and "cd_cruise" not in k_aero:
            aero["cd_cruise"] = float(aero["cd0"]) + (float(aero["cl_cruise"]) ** 2) / (
                math.pi * spec.wing.aspect_ratio * float(aero["oswald_e"])
            )
        if "cd_cruise" in k_aero or "cd0" in k_aero:
            q_cr = 0.5 * float(atm["rho"]) * (spec.mission.v_cruise_ms**2)
            if "drag_cruise_n" not in k_aero:
                aero["drag_cruise_n"] = q_cr * float(geom["s_w"]) * float(aero["cd_cruise"])
            if "l_over_d" not in k_aero:
                aero["l_over_d"] = float(aero["cl_cruise"]) / float(aero["cd_cruise"])
        if "cl_max_eff" in k_aero:
            if "v_stall_ms" not in k_aero:
                aero["v_stall_ms"] = math.sqrt(
                    2.0
                    * mass_cg["w_act_kg"]
                    * G0_MS2
                    / (float(atm["rho"]) * float(geom["s_w"]) * float(aero["cl_max_eff"]))
                )
            if "v_stall_des_ms" not in k_aero:
                aero["v_stall_des_ms"] = math.sqrt(
                    2.0
                    * mass_cg["mtow_des_kg"]
                    * G0_MS2
                    / (float(atm["rho"]) * float(geom["s_w"]) * float(aero["cl_max_eff"]))
                )
            if "v_stall_s2_ms" not in k_aero:
                aero["v_stall_s2_ms"] = math.sqrt(
                    2.0
                    * mass_cg["w_act_kg"]
                    * G0_MS2
                    / (float(atm["rho_35c"]) * float(geom["s_w"]) * float(aero["cl_max_eff"]) * 0.95)
                )
            if "v_lof_ms" not in k_aero:
                aero["v_lof_ms"] = 1.15 * float(aero["v_stall_ms"])
        elif "v_stall_ms" in k_aero:
            v_ratio = float(aero["v_stall_ms"]) / max(v_stall_pre, 1e-12)
            if "v_stall_s2_ms" not in k_aero:
                aero["v_stall_s2_ms"] = float(aero["v_stall_s2_ms"]) * v_ratio
            if "v_lof_ms" not in k_aero:
                aero["v_lof_ms"] = 1.15 * float(aero["v_stall_ms"])

    stab_lvl = fidelity_map["stability"]
    stab = compute_stability(
        spec=spec,
        atm=atm,
        geom=geom,
        mass_cg=mass_cg,
        fidelity=stab_lvl,
    )
    all_warnings.extend(stab["warnings"])
    if stab_lvl in ("L2", "L3") and prov.has_l2_data("stability", spec):
        from vortra_core.calibration.ingestors import ingest_aero_derivatives

        deriv_ds = ingest_aero_derivatives(prov.get_l2_payload("stability", spec))
        d_res = deriv_ds.lookup_by_cl(float(aero["cl_cruise"]))
        all_warnings.extend(d_res["warnings"])
        stab["c_mq"] = float(d_res["cmq"])
        stab["c_n_beta"] = float(d_res["cnb"])
    if stab_lvl == "L3":
        stab.update(prov.get_l3_overrides("stability", spec))
        applied_kcal["stability"] = _apply_kcal(
            stab,
            prov.get_k_cal_map("stability", spec),
            "stability",
            stab_lvl,
            all_warnings,
        )

    prop_lvl = fidelity_map["propulsion"]
    prop_plugin: Any = None
    if prop_lvl in ("L2", "L3") and prov.has_l2_data("propulsion", spec):
        from vortra_core.calibration.ingestors import ingest_thrust_stand

        ts_ds = ingest_thrust_stand(
            prov.get_l2_payload("propulsion", spec),
            diameter_m=spec.propulsion.diameter_m,
            rho_kg_m3=float(atm["rho"]),
            eta_em=spec.propulsion.eta_em,
        )
        prop_plugin = _MeasuredPropPluginAdapter(ts_ds, eta_p_nom_target=spec.propulsion.eta_p)

    prop = compute_propulsion(
        spec=spec,
        atm=atm,
        geom=geom,
        mass_cg=mass_cg,
        aero=aero,
        fidelity=prop_lvl,
        raise_on_collapse=False,
        prop_plugin=prop_plugin,
    )
    all_warnings.extend(prop["warnings"])
    if prop_lvl == "L3":
        prop_ovr = prov.get_l3_overrides("propulsion", spec)
        prop.update(prop_ovr)
        applied_kcal["propulsion"] = _apply_kcal(
            prop,
            prov.get_k_cal_map("propulsion", spec),
            "propulsion",
            prop_lvl,
            all_warnings,
        )
        k_prop = {**prop_ovr, **applied_kcal["propulsion"]}
        if "eta_p_cruise" in k_prop and "eta_tot_cruise" not in k_prop:
            prop["eta_tot_cruise"] = float(prop["eta_p_cruise"]) * spec.propulsion.eta_em
        if "t_real_min" in k_prop:
            if "t_field_min" not in k_prop:
                prop["t_field_min"] = 0.75 * float(prop["t_real_min"])
            if "r_real_km" not in k_prop:
                prop["r_real_km"] = float(prop["t_real_min"]) * 60.0 * spec.mission.v_cruise_ms / 1000.0

    if bool(prop["voltage_collapse"]):
        if not math.isfinite(float(prop["t_real_min"])):
            prop["t_real_min"] = 0.0
        if not math.isfinite(float(prop["t_field_min"])):
            prop["t_field_min"] = 0.0
        if not math.isfinite(float(prop["r_real_km"])):
            prop["r_real_km"] = 0.0
        if not math.isfinite(float(prop["i_cruise_a"])):
            prop["i_cruise_a"] = float(prop["p_el_cruise_w"]) / max(
                spec.battery.nominal_voltage_v, 1e-3
            )
        p_motor_pk_est = (
            spec.propulsion.static_thrust_n
            * spec.mission.v_cruise_ms
            * spec.propulsion.go_around_thrust_factor
        ) / max(float(prop["eta_tot_cruise"]), 1e-9)
        p_pk_est = (
            spec.propulsion.n_motors * p_motor_pk_est
            + spec.propulsion.avionics_power_w
            + spec.propulsion.servo_stall_power_w
        )
        if not math.isfinite(float(prop["i_sag_pk_a"])):
            prop["i_sag_pk_a"] = max(
                p_pk_est / max(spec.battery.go_around_ocv_v, 1e-3),
                spec.battery.i_max_a * 1.05,
            )
        if not math.isfinite(float(prop["esc_min_a"])):
            if spec.propulsion.n_motors == 1:
                prop["esc_min_a"] = math.ceil((1.25 * float(prop["i_sag_pk_a"])) / 5.0) * 5.0
            else:
                i_motor_sag_est = float(prop["i_sag_pk_a"]) * (
                    p_motor_pk_est / max(p_pk_est, 1e-9)
                )
                prop["esc_min_a"] = math.ceil((1.25 * i_motor_sag_est) / 5.0) * 5.0

    loads = compute_loads(
        spec=spec,
        atm=atm,
        geom=geom,
        mass_cg=mass_cg,
        aero=aero,
        stab=stab,
        fidelity=fidelity_map["structures"],
    )
    all_warnings.extend(loads["warnings"])

    structs = compute_structures(
        spec=spec,
        atm=atm,
        geom=geom,
        mass_cg=mass_cg,
        loads=loads,
        fidelity_structures=fidelity_map["structures"],
        fidelity_cardboard=fidelity_map["cardboard"],
        fidelity_joints=fidelity_map["joints"],
    )
    all_warnings.extend(structs["warnings"])
    _skin_sync_keys = (
        "sf_skin_rigid",
        "sf_skin_80",
        "sf_skin_90",
        "sf_skin_env",
        "sf_skin_ambient",
    )
    touched_skin_keys: set[str] = set()
    for sub in ("structures", "cardboard", "joints"):
        if fidelity_map[sub] in ("L2", "L3") and prov.has_l2_data(sub, spec):
            cae_ovr = _load_l2_cae_kv_csv(prov.get_l2_payload(sub, spec))
            structs.update(cae_ovr)
            touched_skin_keys.update(k for k in cae_ovr if k in _skin_sync_keys)
        if fidelity_map[sub] == "L3":
            sub_ovr = prov.get_l3_overrides(sub, spec)
            structs.update(sub_ovr)
            touched_skin_keys.update(k for k in sub_ovr if k in _skin_sync_keys)
            applied_kcal[sub] = _apply_kcal(
                structs, prov.get_k_cal_map(sub, spec), sub, fidelity_map[sub], all_warnings
            )
            touched_skin_keys.update(k for k in applied_kcal[sub] if k in _skin_sync_keys)
            k_sub = {**sub_ovr, **applied_kcal[sub]}
            if sub == "cardboard" and spec.structure.skin_mode != "composite_or_rigid":
                q_ult = float(structs["q_ult_n_per_m"])
                n_dry = float(structs["n_xy_cr_dry_n_per_m"])
                if "k_hum_80" in k_sub and "sf_skin_80" not in k_sub:
                    structs["sf_skin_80"] = (n_dry * float(structs["k_hum_80"])) / q_ult
                if "k_hum_90" in k_sub and "sf_skin_90" not in k_sub:
                    structs["sf_skin_90"] = (n_dry * float(structs["k_hum_90"])) / q_ult
                if ("k_hum_env" in k_sub or "k_hum_ambient" in k_sub) and (
                    "sf_skin_env" not in k_sub and "sf_skin_ambient" not in k_sub
                ):
                    kh_env = float(
                        structs["k_hum_ambient"]
                        if "k_hum_ambient" in k_sub
                        else structs["k_hum_env"]
                    )
                    structs["k_hum_env"] = kh_env
                    structs["k_hum_ambient"] = kh_env
                    structs["sf_skin_env"] = (n_dry * kh_env) / q_ult
                    structs["sf_skin_ambient"] = structs["sf_skin_env"]
            if sub == "joints" and (
                any(k in k_sub for k in ("sf_bear", "sf_shear_out", "sf_net_tension", "sf_petg_xy", "sf_petg_z"))
                and "sf_joints" not in k_sub
            ):
                structs["sf_joints"] = min(
                    float(structs["sf_bear"]),
                    float(structs["sf_shear_out"]),
                    float(structs["sf_net_tension"]),
                    float(structs["sf_petg_xy"]),
                    float(structs["sf_petg_z"]),
                )
    if spec.structure.skin_mode == "composite_or_rigid" and touched_skin_keys:
        synced_sf = float(structs["sf_skin_80"])
        for candidate in _skin_sync_keys:
            if candidate in touched_skin_keys and structs.get(candidate) is not None:
                synced_sf = float(structs[candidate])
                break
        for k_sync in _skin_sync_keys:
            structs[k_sync] = synced_sf

    sch = loads["schrenk"]
    bundle = SolveBundle(
        config_name=spec.name,
        caliber=caliber,
        fidelity_map=fidelity_map,
        atmosphere=AtmosphereResult(
            temperature_c=float(atm["temperature_c"]),
            altitude_m=float(atm["altitude_m"]),
            rho_kg_m3=float(atm["rho"]),
            mu_pa_s=float(atm["mu"]),
            a_ms=float(atm["a"]),
            rho_35c_kg_m3=float(atm["rho_35c"]),
        ),
        geometry=GeometryResult(
            s_w_m2=float(geom["s_w"]),
            c_r_m=float(geom["c_r"]),
            c_t_m=float(geom["c_t"]),
            mac_m=float(geom["mac"]),
            h_eff_r_mm=float(geom["h_eff_r_mm"]),
            h_eff_t_mm=float(geom["h_eff_t_mm"]),
            s_h_m2=float(geom["s_h"]),
            s_v_m2=float(geom["s_v"]),
            s_exp_ratio=float(geom["s_exp_ratio"]),
            s_vtail_tot_m2=float(geom.get("s_vtail_tot", 0.0)),
        ),
        mass=MassCGResult(
            caliber=caliber,
            m_wing_kg=mass_cg["m_wing_kg"],
            m_spar_kg=mass_cg["m_spar_kg"],
            m_boom_kg=mass_cg["m_boom_kg"],
            m_batt_kg=mass_cg["m_batt_kg"],
            oew_kg=mass_cg["oew_kg"],
            payload_kg=mass_cg["payload_kg"],
            mtow_des_kg=mass_cg["mtow_des_kg"],
            w_act_kg=mass_cg["w_act_kg"],
            cg_c1_mm=mass_cg["cg_c1_mm"],
            cg_c3_mm=mass_cg["cg_c3_mm"],
        ),
        aerodynamics=AerodynamicsResult(
            re_cruise=float(aero["re_cruise"]),
            re_stall=float(aero["re_stall"]),
            cl_max_eff=float(aero["cl_max_eff"]),
            delta_cl_trim=float(aero["delta_cl_trim"]),
            v_stall_ms=float(aero["v_stall_ms"]),
            v_stall_des_ms=float(aero["v_stall_des_ms"]),
            v_stall_s2_ms=float(aero["v_stall_s2_ms"]),
            v_lof_ms=float(aero["v_lof_ms"]),
            cf_w=float(aero["cf_w"]),
            ff_w=float(aero["ff_w"]),
            cd0_w=float(aero["cd0_w"]),
            swet_f_m2=float(aero["swet_f_m2"]),
            fineness_f=float(aero["fineness_f"]),
            ff_f=float(aero["ff_f"]),
            cd0_f=float(aero["cd0_f"]),
            cd0_t=float(aero["cd0_t"]),
            cd0_gear_misc=float(aero["cd0_gear_misc"]),
            cd0=float(aero["cd0"]),
            cd0_boom=float(aero.get("cd0_boom", 0.0)),
            oswald_e=float(aero["oswald_e"]),
            cl_cruise=float(aero["cl_cruise"]),
            cd_cruise=float(aero["cd_cruise"]),
            l_over_d=float(aero["l_over_d"]),
            drag_cruise_n=float(aero["drag_cruise_n"]),
        ),
        stability=StabilityResult(
            cl_alpha_w=float(stab["cl_alpha_w"]),
            cl_alpha_h=float(stab["cl_alpha_h"]),
            cl_alpha_v=float(stab["cl_alpha_v"]),
            d_eps_d_alpha=float(stab["d_eps_d_alpha"]),
            delta_xnp_fus=float(stab["delta_xnp_fus"]),
            x_np_mac=float(stab["x_np_mac"]),
            sm_c1=float(stab["sm_c1"]),
            sm_c3=float(stab["sm_c3"]),
            c_n_beta=float(stab["c_n_beta"]),
            c_mq=float(stab["c_mq"]),
        ),
        propulsion=PropulsionBatteryResult(
            eta_p_cruise=float(prop["eta_p_cruise"]),
            eta_tot_cruise=float(prop["eta_tot_cruise"]),
            advance_ratio_j=float(prop["advance_ratio_j"]),
            thrust_cruise_n=float(prop["thrust_cruise_n"]),
            thrust_takeoff_n=float(prop["thrust_takeoff_n"]),
            p_el_cruise_w=float(prop["p_el_cruise_w"]),
            i_cruise_a=float(prop["i_cruise_a"]),
            i_sag_pk_a=float(prop["i_sag_pk_a"]),
            esc_min_a=float(prop["esc_min_a"]),
            t_real_min=float(prop["t_real_min"]),
            t_field_min=float(prop["t_field_min"]),
            r_real_km=float(prop["r_real_km"]),
            s_g_asph_m=float(prop["s_g_asph_m"]),
            s_g_grass_m=float(prop["s_g_grass_m"]),
            roc_s0_ms=float(prop["roc_s0_ms"]),
            voltage_collapse=bool(prop["voltage_collapse"]),
            n_motors=int(prop.get("n_motors", spec.propulsion.n_motors)),
            oei_thrust_margin=(
                float(prop["oei_thrust_margin"])
                if prop.get("oei_thrust_margin") is not None
                else None
            ),
        ),
        loads=LoadsResult(
            n_gust_vc_pos=float(loads["n_gust_vc_pos"]),
            n_gust_vc_neg=float(loads["n_gust_vc_neg"]),
            n_gust_vd_pos=float(loads["n_gust_vd_pos"]),
            n_gust_vd_neg=float(loads["n_gust_vd_neg"]),
            n_design_limit_pos=float(loads["n_design_limit_pos"]),
            n_design_ult_pos=float(loads["n_design_ult_pos"]),
            n_design_limit_neg=float(loads["n_design_limit_neg"]),
            n_design_ult_neg=float(loads["n_design_ult_neg"]),
            delta_l_ht_n=float(loads["delta_l_ht_n"]),
            l_vt_n=float(loads["l_vt_n"]),
            vn_points=[GustEnvelopePoint(**pt) for pt in loads["vn_points"]],
            schrenk=SchrenkResult(
                y_stations_m=sch["y_stations_m"],
                c_schrenk_m=sch["c_schrenk_m"],
                shear_n=sch["shear_n"],
                moment_nm=sch["moment_nm"],
                moment_simpson_nm=float(sch["moment_simpson_nm"]),
                moment_trapz_nm=float(sch["moment_trapz_nm"]),
                quadrature_diff_pct=float(sch["quadrature_diff_pct"]),
                tip_deflection_m=float(sch["tip_deflection_m"]),
                wing_twist_deg=float(sch["wing_twist_deg"]),
            ),
            tail_gust_status=str(loads.get("tail_gust_status", "active")),
        ),
        structures=StructuresResult(
            m_root_ult_nm=float(structs["m_root_ult_nm"]),
            t_root_ult_nm=float(structs["t_root_ult_nm"]),
            i_spar_m4=float(structs["i_spar_m4"]),
            sigma_spar_mpa=float(structs["sigma_spar_mpa"]),
            tau_spar_mpa=float(structs["tau_spar_mpa"]),
            sf_spar=float(structs["sf_spar"]),
            sf_buck=float(structs["sf_buck"]),
            m_boom_ult_nm=float(structs["m_boom_ult_nm"]),
            t_boom_ult_nm=float(structs["t_boom_ult_nm"]),
            theta_boom_deg=float(structs["theta_boom_deg"]),
            sf_boom=float(structs["sf_boom"]),
            q_ult_n_per_m=float(structs["q_ult_n_per_m"]),
            n_xy_cr_dry_n_per_m=float(structs["n_xy_cr_dry_n_per_m"]),
            p_cr_garbowski_n_per_m=float(structs["p_cr_garbowski_n_per_m"]),
            p_f_mckee_n_per_m=float(structs["p_f_mckee_n_per_m"]),
            k_hum_80=float(structs["k_hum_80"]),
            k_hum_90=float(structs["k_hum_90"]),
            k_hum_env=float(structs["k_hum_env"]),
            k_hum_ambient=float(structs.get("k_hum_ambient", structs["k_hum_env"])),
            sf_skin_80=float(structs["sf_skin_80"]),
            sf_skin_90=float(structs["sf_skin_90"]),
            sf_skin_env=float(structs["sf_skin_env"]),
            sf_skin_ambient=float(structs.get("sf_skin_ambient", structs["sf_skin_env"])),
            sf_skin_rigid=(
                float(structs["sf_skin_rigid"])
                if structs.get("sf_skin_rigid") is not None
                else None
            ),
            sf_bear=float(structs["sf_bear"]),
            sf_shear_out=float(structs["sf_shear_out"]),
            sf_net_tension=float(structs["sf_net_tension"]),
            sf_petg_xy=float(structs["sf_petg_xy"]),
            sf_petg_z=float(structs["sf_petg_z"]),
            sf_joints=float(structs["sf_joints"]),
            f_rail_n=float(structs["f_rail_n"]),
        ),
        redlines=RedlineReport(
            hard_passed=True,
            hard_checks=[],
            diagnostic_checks=[],
            open_warns=[],
            open_fails=[],
        ),
        warnings=all_warnings,
        provenance=_build_provenance(fidelity_map, applied_kcal),
    )
    redline_report = evaluate_redlines(spec, bundle)
    diagnostics = {c.symbol: c.value for c in redline_report.diagnostic_checks}
    return bundle.model_copy(update={"redlines": redline_report, "diagnostics": diagnostics})


_PROVENANCE_TAINT_WEIGHT: dict[ProvenanceTier, float] = {
    "measured": 0.0,
    "simulated": 0.5,
    "literature": 0.8,
    "auto-sized": 0.75,
    "assumed": 1.0,
}

# (spec_path, batch_override_key, subsystem, default_tier, scale_floor, lower_bound, upper_bound)
_TAINT_INPUT_SPECS: tuple[
    tuple[str, str, str, ProvenanceTier, float, float | None, float | None], ...
] = (
    ("wing.span_m", "span_m", "aerodynamics", "assumed", 1e-3, 1e-3, None),
    ("wing.aspect_ratio", "aspect_ratio", "aerodynamics", "assumed", 1e-2, 1e-3, None),
    ("wing.taper_ratio", "taper_ratio", "aerodynamics", "assumed", 1e-2, 1e-4, 1.0),
    ("wing.sweep_qc_deg", "sweep_qc_deg", "aerodynamics", "literature", 1.0, -84.9, 84.9),
    ("wing.rib_spacing_m", "rib_spacing_m", "cardboard", "assumed", 1e-3, 1e-4, None),
    ("airfoil.cl_max_2d", "cl_max_2d", "aerodynamics", "literature", 1e-2, 1e-3, None),
    ("airfoil.cm0", "cm0", "aerodynamics", "literature", 1e-2, None, None),
    ("airfoil.f_rough", "f_rough", "aerodynamics", "assumed", 1e-2, 1e-4, 1.0),
    ("flap.delta_cl_max", "dcl_flap", "aerodynamics", "assumed", 1e-2, 0.0, None),
    ("fuselage.cd_misc", "cd_misc", "aerodynamics", "assumed", 1e-4, 0.0, None),
    ("propulsion.eta_p", "eta_p_nom", "propulsion", "literature", 1e-2, 1e-4, 1.0),
    ("propulsion.static_thrust_n", "static_thrust_n", "propulsion", "literature", 0.1, 1e-3, None),
    ("battery.capacity_ah", "capacity_ah", "propulsion", "assumed", 0.05, 1e-3, None),
    ("battery.dcir_ohm", "dcir_ohm", "propulsion", "assumed", 1e-3, 1e-5, None),
    ("battery.peukert_n", "peukert_n", "propulsion", "literature", 1e-2, 1.0, None),
    ("structure.spar_xc_pa", "spar_xc_pa", "structures", "literature", 1.0e6, 1e3, None),
    ("cardboard.d11_nm", "cardboard_d11_nm", "cardboard", "literature", 1e-2, 1e-3, None),
    ("cardboard.coating_factor", "cardboard_coating_factor", "cardboard", "assumed", 1e-2, 1e-3, None),
    ("joints.d_pin_m", "d_pin_m", "joints", "assumed", 1e-4, 1e-4, None),
)


def _perturbed_value(
    x0: float,
    floor: float,
    lo: float | None,
    hi: float | None,
) -> float:
    """Compute a valid bounded perturbation, flipping backward when forward exceeds upper bound."""
    dx = max(abs(x0) * 0.01, floor)
    x_cand = x0 + dx
    if hi is not None and x_cand > hi:
        x_back = x0 - dx
        if lo is None or x_back >= lo:
            x_cand = x_back
        else:
            x_cand = lo if abs(x0 - lo) >= abs(hi - x0) else hi
    if lo is not None and x_cand < lo:
        x_cand = lo
    if hi is not None and x_cand > hi:
        x_cand = hi
    return float(x_cand)

_TAINT_KPI_PATHS: tuple[tuple[str, tuple[str, str]], ...] = (
    ("v_stall_ms", ("aerodynamics", "v_stall_ms")),
    ("l_over_d", ("aerodynamics", "l_over_d")),
    ("sm_c1", ("stability", "sm_c1")),
    ("t_real_min", ("propulsion", "t_real_min")),
    ("sf_spar", ("structures", "sf_spar")),
    ("sf_skin_80", ("structures", "sf_skin_80")),
    ("sf_joints", ("structures", "sf_joints")),
)


def _get_attr_path(obj: Any, path: str) -> float:
    cur = obj
    for part in path.split("."):
        cur = getattr(cur, part)
    return float(cur)


def _set_attr_path(obj: Any, path: str, value: float) -> None:
    parts = path.split(".")
    cur = obj
    for part in parts[:-1]:
        cur = getattr(cur, part)
    setattr(cur, parts[-1], value)


def _resolve_input_tier(
    spec: AircraftSpec,
    path: str,
    subsystem: str,
    default_tier: ProvenanceTier,
    fidelity_map: dict[str, FidelityLevel],
) -> ProvenanceTier:
    if path in spec.provenance:
        return spec.provenance[path]
    lvl = fidelity_map.get(subsystem, "L1")
    if lvl == "L3":
        return "measured"
    if lvl == "L2":
        return "simulated"
    return default_tier


_RIGID_SKIN_TAINT_REPLACEMENTS: dict[
    str, tuple[str, str, str, ProvenanceTier, float, float | None, float | None]
] = {
    "cardboard.d11_nm": (
        "rigid_skin.t_skin_m",
        "rigid_t_skin_m",
        "structures",
        "assumed",
        1e-5,
        1e-4,
        None,
    ),
    "cardboard.coating_factor": (
        "rigid_skin.tau_allow_pa",
        "rigid_tau_allow_pa",
        "structures",
        "assumed",
        1e5,
        1e4,
        None,
    ),
}


_AUTO_SIZED_EXTRA_SPECS: tuple[
    tuple[str, str, str, ProvenanceTier, float, float | None, float | None], ...
] = (
    ("wing.x_spar_m", "", "stability", "auto-sized", 1e-2, 0.0, None),
    ("tail.volume_h", "volume_h", "stability", "auto-sized", 1e-2, 1e-3, None),
    ("structure.spar_od_m", "spar_od_m", "structures", "auto-sized", 1e-3, 1e-3, None),
    ("structure.spar_thickness_m", "spar_thickness_m", "structures", "auto-sized", 1e-4, 1e-4, None),
)


def _get_taint_input_specs(
    spec: AircraftSpec,
) -> tuple[tuple[str, str, str, ProvenanceTier, float, float | None, float | None], ...]:
    base = (
        _TAINT_INPUT_SPECS
        if spec.structure.skin_mode != "composite_or_rigid"
        else tuple(_RIGID_SKIN_TAINT_REPLACEMENTS.get(entry[0], entry) for entry in _TAINT_INPUT_SPECS)
    )
    extras: list[tuple[str, str, str, ProvenanceTier, float, float | None, float | None]] = []
    for entry in _AUTO_SIZED_EXTRA_SPECS:
        path = entry[0]
        if path == "tail.volume_h" and spec.tail.tail_type == "tailless":
            continue
        if spec.provenance.get(path) == "auto-sized":
            extras.append(entry)
    if not extras:
        return base
    return base + tuple(extras)


def compute_taint_tracking(
    spec: AircraftSpec,
    base_bundle: SolveBundle,
    *,
    mode: FidelityLevel | None = None,
    caliber: Literal["limit", "bom"] = "limit",
    provider: FidelityProvider | None = None,
) -> tuple[float, dict[str, float]]:
    """Compute P734 Taint Tracking % and per-KPI / per-input breakdown via hybrid perturbation."""
    fidelity_map = base_bundle.fidelity_map
    taint_specs = _get_taint_input_specs(spec)
    tiers = [
        _resolve_input_tier(spec, path, sub, default_tier, fidelity_map)
        for path, _bkey, sub, default_tier, _floor, _lo, _hi in taint_specs
    ]
    tier_weights = np.asarray([_PROVENANCE_TAINT_WEIGHT[t] for t in tiers], dtype=np.float64)

    base_kpis = {
        kpi_name: float(getattr(getattr(base_bundle, grp), attr))
        for kpi_name, (grp, attr) in _TAINT_KPI_PATHS
    }

    unique_lvls = set(fidelity_map.values())
    has_non_batch_key = any(bkey == "" for _, bkey, *_ in taint_specs)
    can_use_batch = (
        len(unique_lvls) == 1
        and next(iter(unique_lvls)) in ("L0", "L1")
        and not has_non_batch_key
    )
    n_inputs = len(taint_specs)

    # Sensitivity matrix S[k, i] = |(KPI_k(x_pert_i) - KPI_k(x))| / max(|KPI_k(x)|, 1e-9)
    sens_mat = np.zeros((len(_TAINT_KPI_PATHS), n_inputs), dtype=np.float64)

    def _effective_bounds(
        path: str, lo: float | None, hi: float | None
    ) -> tuple[float | None, float | None]:
        if path == "wing.span_m":
            eff_lo = max(lo or 1e-3, spec.wing.eff_mask_m + 1e-4)
            return eff_lo, hi
        if path == "joints.d_pin_m":
            eff_hi = min(hi, spec.joints.w_tab_m * 0.99) if hi is not None else spec.joints.w_tab_m * 0.99
            return lo, eff_hi
        if path == "structure.spar_od_m":
            eff_lo = max(lo or 1e-3, 2.0 * spec.structure.spar_thickness_m + 1e-4)
            return eff_lo, hi
        if path == "structure.spar_thickness_m":
            eff_hi = (
                min(hi, 0.49 * spec.structure.spar_od_m)
                if hi is not None
                else 0.49 * spec.structure.spar_od_m
            )
            return lo, eff_hi
        return lo, hi

    if can_use_batch:
        eff_mode: FidelityLevel = next(iter(unique_lvls))
        ovr: dict[str, np.ndarray] = {}
        for i, (path, bkey, _sub, _dt, floor, lo, hi) in enumerate(taint_specs):
            x0 = _get_attr_path(spec, path)
            eff_lo, eff_hi = _effective_bounds(path, lo, hi)
            x_pert = _perturbed_value(x0, floor, eff_lo, eff_hi)
            arr = np.full(n_inputs, x0, dtype=np.float64)
            arr[i] = x_pert
            ovr[bkey] = arr

        batch_res = solve_batch(spec, overrides=ovr, mode=eff_mode, caliber=caliber)
        for k_idx, (kpi_name, _loc) in enumerate(_TAINT_KPI_PATHS):
            b0 = base_kpis[kpi_name]
            denom = max(abs(b0), 1e-9)
            vec = np.asarray(batch_res[kpi_name], dtype=np.float64)
            diff = np.abs(vec - b0)
            diff = np.where(np.isfinite(diff), diff, 0.0)
            sens_mat[k_idx, :] = diff / denom
    else:
        for i, (path, _bkey, _sub, _dt, floor, lo, hi) in enumerate(taint_specs):
            x0 = _get_attr_path(spec, path)
            eff_lo, eff_hi = _effective_bounds(path, lo, hi)
            x_pert = _perturbed_value(x0, floor, eff_lo, eff_hi)
            spec_p = spec.model_copy(deep=True)
            try:
                _set_attr_path(spec_p, path, x_pert)
                b_p = _solve_single_core(spec_p, mode=mode, caliber=caliber, provider=provider)
            except Exception:
                continue
            for k_idx, (kpi_name, (grp, attr)) in enumerate(_TAINT_KPI_PATHS):
                b0 = base_kpis[kpi_name]
                bp_val = float(getattr(getattr(b_p, grp), attr))
                if math.isfinite(bp_val):
                    sens_mat[k_idx, i] = abs(bp_val - b0) / max(abs(b0), 1e-9)

    breakdown: dict[str, float] = {}
    kpi_norm_weights: list[np.ndarray] = []

    for k_idx, (kpi_name, _loc) in enumerate(_TAINT_KPI_PATHS):
        row = sens_mat[k_idx, :]
        row_sum = float(np.sum(row))
        if row_sum > 1e-15:
            w_norm = row / row_sum
        else:
            w_norm = np.full(n_inputs, 1.0 / n_inputs, dtype=np.float64)
        kpi_norm_weights.append(w_norm)
        kpi_taint = float(np.clip(100.0 * float(np.dot(w_norm, tier_weights)), 0.0, 100.0))
        breakdown[f"kpi.{kpi_name}"] = kpi_taint

    mean_weights = np.mean(np.vstack(kpi_norm_weights), axis=0)
    w_tot = float(np.sum(mean_weights))
    if w_tot > 1e-15:
        mean_weights = mean_weights / w_tot
    else:
        mean_weights = np.full(n_inputs, 1.0 / n_inputs, dtype=np.float64)

    overall_taint = float(np.clip(100.0 * float(np.dot(mean_weights, tier_weights)), 0.0, 100.0))
    for i, (path, _bkey, _sub, _dt, _floor, _lo, _hi) in enumerate(taint_specs):
        breakdown[f"input.{path}"] = float(100.0 * mean_weights[i] * tier_weights[i])
        breakdown[f"sensitivity.{path}"] = float(100.0 * mean_weights[i])

    return overall_taint, breakdown


def solve_single(
    spec: AircraftSpec,
    mode: FidelityLevel | None = None,
    caliber: Literal["limit", "bom"] = "limit",
    provider: FidelityProvider | None = None,
) -> SolveBundle:
    """Solve a single weight caliber ('limit' or 'bom') across all subsystems with Taint Tracking %."""
    bundle = _solve_single_core(spec, mode=mode, caliber=caliber, provider=provider)
    taint_pct, taint_breakdown = compute_taint_tracking(
        spec, bundle, mode=mode, caliber=caliber, provider=provider
    )
    return bundle.model_copy(
        update={"taint_pct": taint_pct, "taint_breakdown": taint_breakdown}
    )


def solve(
    spec: AircraftSpec,
    mode: FidelityLevel | None = None,
    caliber: CaliberMode | None = None,
    provider: FidelityProvider | None = None,
) -> SolveBundle | DualCaliberBundle:
    """Solve single caliber ('limit' or 'bom') or dual caliber ('both')."""
    cal = caliber or spec.mission.caliber_mode
    if cal == "both":
        b_lim = solve_single(spec, mode=mode, caliber="limit", provider=provider)
        b_bom = solve_single(spec, mode=mode, caliber="bom", provider=provider)
        return DualCaliberBundle(limit=b_lim, bom=b_bom, requested_caliber="both")
    return solve_single(spec, mode=mode, caliber=cal, provider=provider)


def _schrenk_root_loads_batch(
    *,
    span_m: np.ndarray,
    aspect_ratio: np.ndarray,
    taper_ratio: np.ndarray,
    weight_n: np.ndarray,
    n_ult: np.ndarray,
    m_wing_kg: np.ndarray,
    m_batt_kg: np.ndarray,
    y_batt_m: np.ndarray,
    cm0: np.ndarray,
    q_dive_pa: np.ndarray,
    s_w_m2: np.ndarray,
    sf_ult: np.ndarray,
    x_spar_xc: float = 0.30,
    n_int: int = 40,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized (N, n_int+1) Schrenk root V/M/T matching loads.compute_schrenk_loads to < 1e-12."""
    b = span_m[:, None]
    ar = aspect_ratio[:, None]
    lam = taper_ratio[:, None]
    sw = s_w_m2[:, None]

    eta = np.linspace(0.0, 1.0, n_int + 1, dtype=np.float64)[None, :]  # (1, 41)
    half_b = 0.5 * b
    y = eta * half_b  # (N, 41)
    c_r = 2.0 * (b / ar) / (1.0 + lam)
    c_y = c_r * (1.0 - (1.0 - lam) * eta)
    c_ell = (4.0 * sw / (math.pi * b)) * np.sqrt(np.maximum(0.0, 1.0 - eta**2))
    c_sch = 0.5 * (c_y + c_ell)

    half_lift_ult = 0.5 * weight_n * n_ult
    l_y = c_sch * (half_lift_ult[:, None] / np.trapezoid(c_sch, y, axis=1)[:, None])

    half_wing_wt_ult = 0.5 * m_wing_kg * G0_MS2 * n_ult
    w_wing_y = c_y * (half_wing_wt_ult[:, None] / np.trapezoid(c_y, y, axis=1)[:, None])
    p_net = l_y - w_wing_y

    dx = np.diff(y, axis=1)
    seg_v = 0.5 * (p_net[:, :-1] + p_net[:, 1:]) * dx
    v_dist = np.zeros_like(p_net)
    v_dist[:, :-1] = np.cumsum(seg_v[:, ::-1], axis=1)[:, ::-1]

    f_batt_half = 0.5 * m_batt_kg * G0_MS2 * n_ult
    v_root = v_dist[:, 0] - f_batt_half
    m_root = np.trapezoid(v_dist, y, axis=1) - f_batt_half * y_batt_m

    t_aero_dist = q_dive_pa[:, None] * (c_y**2) * np.abs(cm0[:, None]) * sf_ult[:, None]
    t_ecc_dist = l_y * (x_spar_xc - 0.25) * c_y
    t_root = np.trapezoid(t_aero_dist + t_ecc_dist, y, axis=1)
    return m_root, t_root, v_root


def solve_batch(
    spec: AircraftSpec,
    overrides: dict[str, np.ndarray | float],
    mode: FidelityLevel = "L1",
    caliber: Literal["limit", "bom"] = "limit",
    raise_on_collapse: bool = False,
) -> dict[str, Any]:
    """Fully vectorized (N,) float64 batch solver with < 1e-12 scalar parity."""
    if mode in ("L2", "L3"):
        raise MissingFidelityDataError("solve_batch supports analytical L0/L1 modes only")

    # Determine batch size N
    n_batch = 1
    arr_ovr: dict[str, np.ndarray] = {}
    for k, v in overrides.items():
        arr = as_float64(v, f"overrides[{k}]")
        if arr.ndim == 1:
            if n_batch == 1:
                n_batch = arr.shape[0]
            elif arr.shape[0] != n_batch:
                raise PhysicsDomainError(
                    f"Mismatched batch length for '{k}': expected {n_batch}, got {arr.shape[0]}"
                )
        arr_ovr[k] = arr

    def _get(name: str, default: float) -> np.ndarray:
        if name in arr_ovr:
            a = arr_ovr[name]
            return np.broadcast_to(a, (n_batch,)).astype(np.float64, copy=False)
        return np.full(n_batch, float(default), dtype=np.float64)

    temp_c = _get("temperature_c", spec.mission.temperature_c)
    alt_m = _get("altitude_m", spec.mission.altitude_m)
    atm = compute_atmosphere(temperature_c=temp_c, altitude_m=alt_m, fidelity=mode)
    rho = np.broadcast_to(np.asarray(atm["rho"], dtype=np.float64), (n_batch,))
    rho35 = np.broadcast_to(np.asarray(atm["rho_35c"], dtype=np.float64), (n_batch,))
    mu = np.broadcast_to(np.asarray(atm["mu"], dtype=np.float64), (n_batch,))
    a_sound = np.broadcast_to(np.asarray(atm["a"], dtype=np.float64), (n_batch,))

    span_m = _get("span_m", spec.wing.span_m)
    ar = _get("aspect_ratio", spec.wing.aspect_ratio)
    lam = _get("taper_ratio", spec.wing.taper_ratio)
    rib_sp = _get("rib_spacing_m", spec.wing.rib_spacing_m)
    volume_h = _get("volume_h", spec.tail.volume_h)
    geom = compute_geometry(
        span_m=span_m,
        aspect_ratio=ar,
        taper_ratio=lam,
        ht_ratio=spec.wing.ht_ratio,
        tc_ratio=spec.airfoil.thickness_ratio,
        eff_mask_m=spec.wing.eff_mask_m,
        volume_h=volume_h,
        volume_v=spec.tail.volume_v,
        arm_h_m=spec.tail.arm_h_m,
        arm_v_m=spec.tail.arm_v_m,
        tail_type=spec.tail.tail_type,
        v_tail_dihedral_deg=spec.tail.v_tail_dihedral_deg,
        winglet_area_m2=spec.tail.winglet_area_m2,
    )
    s_w = np.asarray(geom["s_w"], dtype=np.float64)
    c_r = np.asarray(geom["c_r"], dtype=np.float64)
    mac = np.asarray(geom["mac"], dtype=np.float64)
    s_h = np.asarray(geom["s_h"], dtype=np.float64)
    s_v = np.asarray(geom["s_v"], dtype=np.float64)
    s_vtail_tot = np.asarray(geom["s_vtail_tot"], dtype=np.float64)
    s_exp = np.asarray(geom["s_exp_ratio"], dtype=np.float64)

    base_geom = compute_geometry(
        span_m=spec.wing.span_m,
        aspect_ratio=spec.wing.aspect_ratio,
        taper_ratio=spec.wing.taper_ratio,
        ht_ratio=spec.wing.ht_ratio,
        tc_ratio=spec.airfoil.thickness_ratio,
        eff_mask_m=spec.wing.eff_mask_m,
        volume_h=spec.tail.volume_h,
        volume_v=spec.tail.volume_v,
        arm_h_m=spec.tail.arm_h_m,
        arm_v_m=spec.tail.arm_v_m,
        tail_type=spec.tail.tail_type,
        v_tail_dihedral_deg=spec.tail.v_tail_dihedral_deg,
        winglet_area_m2=spec.tail.winglet_area_m2,
    )
    base_mass = compute_mass_cg(spec, base_geom, caliber=caliber)

    if spec.wing.wing_mass_override_kg is not None:
        m_wing = np.full(n_batch, spec.wing.wing_mass_override_kg, dtype=np.float64)
    else:
        m_wing = np.asarray(
            compute_wing_mass_kg(
                s_w_m2=s_w,
                span_m=span_m,
                rib_spacing_m=rib_sp,
                wing_base_mass_kg=spec.wing.wing_base_mass_kg,
                wing_ref_area_m2=spec.wing.wing_ref_area_m2,
                wing_ref_rib_pitch_m=spec.wing.wing_ref_rib_pitch_m,
                wing_rib_increment_kg=spec.wing.wing_rib_increment_kg,
            ),
            dtype=np.float64,
        )

    spar_od = _get("spar_od_m", spec.structure.spar_od_m)
    spar_thick = _get("spar_thickness_m", spec.structure.spar_thickness_m)
    spar_sec_batch = compute_tube_section(spar_od, spar_thick)
    m_spar_batch = (
        np.asarray(spar_sec_batch["area"], dtype=np.float64)
        * span_m
        * spec.structure.spar_rho_kg_m3
    )

    boom_od = _get("boom_od_m", spec.structure.boom_od_m)
    boom_sec_batch = compute_tube_section(boom_od, spec.structure.boom_thickness_m)
    boom_mult = (
        0.0
        if spec.tail.tail_type == "tailless"
        else (2.0 if spec.structure.boom_layout == "twin_boom" else 1.0)
    )
    m_boom_batch = (
        boom_mult
        * np.asarray(boom_sec_batch["area"], dtype=np.float64)
        * spec.structure.boom_length_m
        * spec.structure.boom_rho_kg_m3
    )

    m_wing_diff = m_wing - base_mass["m_wing_kg"]
    m_spar_diff = m_spar_batch - base_mass["m_spar_kg"]
    m_boom_diff = (
        np.zeros(n_batch, dtype=np.float64)
        if spec.tail.tail_type == "tailless"
        else (m_boom_batch - base_mass["m_boom_kg"])
    )
    oew_delta = _get("oew_delta_kg", 0.0)

    if spec.bom_items:
        wing_items = [
            it
            for it in spec.bom_items
            if it.formula_rule == "wing" and it.measured_mass_kg is None
        ]
        spar_items = [
            it
            for it in spec.bom_items
            if it.formula_rule == "spar" and it.measured_mass_kg is None
        ]
        boom_items = (
            []
            if spec.tail.tail_type == "tailless"
            else [
                it
                for it in spec.bom_items
                if it.formula_rule == "boom" and it.measured_mass_kg is None
            ]
        )
        wing_count = len(wing_items)
        spar_count = len(spar_items)
        boom_count = len(boom_items)
        wing_arm_sum = sum(it.x_arm_m for it in wing_items)
        spar_arm_sum = sum(it.x_arm_m for it in spar_items)
        boom_arm_sum = sum(it.x_arm_m for it in boom_items)

        oew_kg = (
            base_mass["oew_kg"]
            + wing_count * m_wing_diff
            + spar_count * m_spar_diff
            + boom_count * m_boom_diff
            + oew_delta
        )
        mtow_des = (
            _get("mtow_des_kg", 0.0)
            if "mtow_des_kg" in arr_ovr
            else (oew_kg + base_mass["payload_kg"])
        )
        w_act = (
            _get("w_act_kg", spec.mission.mtow_limit_kg)
            if caliber == "limit"
            else mtow_des
        )

        base_moment_c3 = base_mass["oew_kg"] * (base_mass["cg_c3_mm"] / 1000.0)
        base_moment_c1 = base_mass["mtow_des_kg"] * (base_mass["cg_c1_mm"] / 1000.0)
        moment_c3 = (
            base_moment_c3
            + wing_arm_sum * m_wing_diff
            + spar_arm_sum * m_spar_diff
            + boom_arm_sum * m_boom_diff
            + oew_delta * spec.wing.x_spar_m
        )
        moment_c1 = base_moment_c1 + (moment_c3 - base_moment_c3)
        cg_c3_m = moment_c3 / oew_kg
        cg_c1_m = moment_c1 / mtow_des
    else:
        oew_kg = base_mass["oew_kg"] + m_wing_diff + m_spar_diff + m_boom_diff + oew_delta
        mtow_des = (
            _get("mtow_des_kg", 0.0)
            if "mtow_des_kg" in arr_ovr
            else (oew_kg + base_mass["payload_kg"])
        )
        w_act = (
            _get("w_act_kg", spec.mission.mtow_limit_kg)
            if caliber == "limit"
            else mtow_des
        )
        cg_c3_m = np.full(n_batch, spec.wing.x_spar_m, dtype=np.float64)
        cg_c1_m = (
            oew_kg * spec.wing.x_spar_m
            + base_mass["payload_kg"] * spec.mission.payload_x_m
        ) / mtow_des

    v_cr = _get("v_cruise_ms", spec.mission.v_cruise_ms)
    f_rough = _get("f_rough", spec.airfoil.f_rough)
    cd_misc = _get("cd_misc", spec.fuselage.cd_misc)
    sweep_qc = _get("sweep_qc_deg", spec.wing.sweep_qc_deg)
    cl_max_2d = _get("cl_max_2d", spec.airfoil.cl_max_2d)
    cm0 = _get("cm0", spec.airfoil.cm0)
    dcl_flap = _get("dcl_flap", spec.flap.delta_cl_max)

    aero = compute_aerodynamics_batch(
        w_act_kg=w_act,
        mtow_des_kg=mtow_des,
        cg_c1_m=cg_c1_m,
        span_m=span_m,
        aspect_ratio=ar,
        taper_ratio=lam,
        sweep_qc_deg=sweep_qc,
        s_w_m2=s_w,
        c_r_m=c_r,
        mac_m=mac,
        s_h_m2=s_h,
        s_v_m2=s_v,
        s_exp_ratio=s_exp,
        eff_mask_m=spec.wing.eff_mask_m,
        x_spar_m=spec.wing.x_spar_m,
        tc_ratio=spec.airfoil.thickness_ratio,
        max_tc_xc=spec.airfoil.max_thickness_xc,
        cl_max_2d=cl_max_2d,
        cm0=cm0,
        f_rough=f_rough,
        dcl_flap=dcl_flap,
        flap_dcd0=spec.flap.delta_cd0,
        fus_w_m=spec.fuselage.width_m,
        fus_h_m=spec.fuselage.height_m,
        fus_l_m=spec.fuselage.length_m,
        fus_shape=spec.fuselage.shape,
        fus_k_taper=spec.fuselage.k_taper,
        fus_swet_l0_m2=spec.fuselage.swet_l0_m2,
        cd_misc=cd_misc,
        tail_cd=spec.tail.cd_t,
        l_h_m=spec.tail.arm_h_m,
        gear_dq_m2=spec.gear.dq_m2,
        v_cruise_ms=v_cr,
        v_stall_req_ms=spec.mission.v_stall_req_ms,
        rho_kg_m3=rho,
        rho_35c_kg_m3=rho35,
        mu_pa_s=mu,
        a_ms=a_sound,
        fidelity=mode,
        tail_type=spec.tail.tail_type,
        s_vtail_tot_m2=s_vtail_tot if spec.tail.tail_type == "v_tail" else None,
        boom_layout=spec.structure.boom_layout,
        boom_od_m=boom_od,
        boom_length_m=spec.structure.boom_length_m,
    )

    x_w_qc = np.where(
        spec.fuselage.x_w_root_qc_m is not None,
        float(spec.fuselage.x_w_root_qc_m or 0.0),
        np.maximum(0.0, spec.wing.x_spar_m - 0.05 * c_r),
    )
    z_w = spec.fuselage.z_w_m if spec.fuselage.z_w_m is not None else -0.5 * spec.fuselage.height_m
    stab = compute_stability_batch(
        span_m=span_m,
        aspect_ratio=ar,
        taper_ratio=lam,
        sweep_qc_deg=sweep_qc,
        s_w_m2=s_w,
        mac_m=mac,
        s_exp_ratio=s_exp,
        s_v_m2=s_v,
        x_spar_m=spec.wing.x_spar_m,
        cg_c1_m=cg_c1_m,
        cg_c3_m=cg_c3_m,
        eta_af=spec.airfoil.eta_af,
        fus_w_m=spec.fuselage.width_m,
        fus_h_m=spec.fuselage.height_m,
        fus_l_m=spec.fuselage.length_m,
        fus_k_taper_side=spec.fuselage.k_taper_side,
        x_w_root_qc_m=x_w_qc,
        z_w_m=z_w,
        volume_h=volume_h,
        volume_v=spec.tail.volume_v,
        arm_h_m=spec.tail.arm_h_m,
        ar_h=spec.tail.ar_h,
        ar_v=spec.tail.ar_v,
        eta_h=spec.tail.eta_h,
        eta_af_t=spec.tail.eta_af_t,
        mach=v_cr / a_sound,
        fidelity=mode,
        s_h_m2=s_h,
        arm_v_m=spec.tail.arm_v_m,
        tail_type=spec.tail.tail_type,
    )

    eta_p_nom = _get("eta_p_nom", spec.propulsion.eta_p) * _get("eta_tot_scale", 1.0)
    static_thrust = _get("static_thrust_n", spec.propulsion.static_thrust_n)
    v0_default = spec.battery.V_0_v if spec.battery.V_0_v is not None else spec.battery.nominal_voltage_v
    k1_default = spec.battery.k_1_v_per_ah if spec.battery.k_1_v_per_ah is not None else (0.0 if mode == "L0" else 0.30)

    prop = compute_propulsion_batch(
        w_act_kg=w_act,
        mtow_des_kg=mtow_des,
        drag_cruise_n=aero["drag_cruise_n"],
        cd0=aero["cd0"],
        s_w_m2=s_w,
        span_m=span_m,
        aspect_ratio=ar,
        oswald_e=aero["oswald_e"],
        cl_max_eff=aero["cl_max_eff"],
        v_cruise_ms=v_cr,
        v_lof_ms=aero["v_lof_ms"],
        rho_kg_m3=rho,
        diameter_m=spec.propulsion.diameter_m,
        pitch_m=spec.propulsion.pitch_m,
        eta_p_nom=eta_p_nom,
        eta_em=spec.propulsion.eta_em,
        static_thrust_n=static_thrust,
        rpm_nominal=spec.propulsion.rpm_nominal,
        avionics_power_w=spec.propulsion.avionics_power_w,
        servo_stall_power_w=spec.propulsion.servo_stall_power_w,
        go_around_thrust_factor=spec.propulsion.go_around_thrust_factor,
        mu_asphalt=spec.gear.mu_asphalt,
        mu_grass=spec.gear.mu_grass,
        z_cg_m=spec.gear.z_cg_m,
        capacity_ah=_get("capacity_ah", spec.battery.capacity_ah),
        nominal_voltage_v=spec.battery.nominal_voltage_v,
        v0_v=_get("v0_v", v0_default),
        k1_v_per_ah=_get("k1_v_per_ah", k1_default),
        v_cutoff_v=spec.battery.V_cutoff_v,
        dcir_ohm=_get("dcir_ohm", spec.battery.dcir_ohm),
        peukert_n=_get("peukert_n", spec.battery.peukert_n),
        peukert_rt_h=spec.battery.peukert_rt_h,
        dod=spec.battery.dod,
        go_around_ocv_v=spec.battery.go_around_ocv_v,
        n_motors=spec.propulsion.n_motors,
        fidelity=mode,
        raise_on_collapse=raise_on_collapse,
    )

    l_v = spec.tail.arm_v_m if spec.tail.arm_v_m is not None else spec.tail.arm_h_m
    k_z = spec.tail.yaw_radius_of_gyration_m if spec.tail.yaw_radius_of_gyration_m is not None else 0.25 * span_m
    gust = compute_astm_gust_vn(
        weight_n=w_act * G0_MS2,
        s_w_m2=s_w,
        mac_m=mac,
        cl_alpha_w=stab["cl_alpha_w"],
        cl_alpha_h=stab["cl_alpha_h"],
        cl_alpha_v=stab["cl_alpha_v"],
        s_h_m2=s_h,
        s_v_m2=s_v,
        ar_v=spec.tail.ar_v,
        l_v_m=l_v,
        d_eps_d_alpha=stab["d_eps_d_alpha"],
        k_z_m=k_z,
        rho_kg_m3=rho,
        v_stall_ms=aero["v_stall_ms"],
        v_cruise_ms=v_cr,
        v_dive_ms=v_cr * spec.mission.v_dive_ratio,
        n_lim_pos=spec.structure.n_lim_pos,
        n_lim_neg=spec.structure.n_lim_neg,
        sf_ult=spec.structure.sf_ult,
        u_de_vc_ms=spec.structure.gust_u_de_vc_ms,
        u_de_vd_ms=spec.structure.gust_u_de_vd_ms,
        tail_type=spec.tail.tail_type,
    )
    n_ult_applied = (
        np.full(n_batch, spec.structure.n_lim_pos * spec.structure.sf_ult, dtype=np.float64)
        if mode == "L0"
        else np.asarray(gust["n_design_ult_pos"], dtype=np.float64)
    )

    if mode == "L0":
        m_root_ovr = None
        t_root_ovr = None
        v_root_ovr = None
    else:
        q_dive = 0.5 * rho * ((v_cr * spec.mission.v_dive_ratio) ** 2)
        m_root_ovr, t_root_ovr, v_root_ovr = _schrenk_root_loads_batch(
            span_m=span_m,
            aspect_ratio=ar,
            taper_ratio=lam,
            weight_n=w_act * G0_MS2,
            n_ult=n_ult_applied,
            m_wing_kg=m_wing,
            m_batt_kg=np.full(n_batch, base_mass["m_batt_kg"], dtype=np.float64),
            y_batt_m=np.full(n_batch, spec.wing.y_batt_m, dtype=np.float64),
            cm0=cm0,
            q_dive_pa=q_dive,
            s_w_m2=s_w,
            sf_ult=np.full(n_batch, spec.structure.sf_ult, dtype=np.float64),
        )

    cb_scale = _get("cardboard_scale", 1.0)
    cb_d11 = _get("cardboard_d11_nm", spec.cardboard.d11_nm) * cb_scale
    cb_coat = _get("cardboard_coating_factor", spec.cardboard.coating_factor)
    rh_pct = _get("relative_humidity_pct", spec.mission.relative_humidity_pct)
    d_pin = _get("d_pin_m", spec.joints.d_pin_m)
    t_joint = spec.joints.t_joint_m if spec.joints.t_joint_m is not None else spar_thick
    rigid_t_skin_m = _get("rigid_t_skin_m", spec.rigid_skin.t_skin_m)
    rigid_tau_allow_pa = _get("rigid_tau_allow_pa", spec.rigid_skin.tau_allow_pa)
    structs = compute_structures_batch(
        w_act_kg=w_act,
        m_wing_kg=m_wing,
        m_batt_kg=base_mass["m_batt_kg"],
        payload_kg=base_mass["payload_kg"],
        span_m=span_m,
        c_r_m=c_r,
        mac_m=mac,
        s_w_m2=s_w,
        s_h_m2=s_h,
        s_v_m2=s_v,
        l_h_m=spec.tail.arm_h_m,
        y_batt_m=spec.wing.y_batt_m,
        rib_spacing_m=rib_sp,
        cm0=cm0,
        v_cruise_ms=v_cr,
        v_dive_ratio=spec.mission.v_dive_ratio,
        rho_kg_m3=rho,
        temperature_c=temp_c,
        relative_humidity_pct=rh_pct,
        spar_od_m=spar_od,
        spar_thickness_m=spar_thick,
        spar_e_pa=spec.structure.spar_e_pa,
        spar_xc_pa=_get("spar_xc_pa", spec.structure.spar_xc_pa),
        spar_s_pa=spec.structure.spar_s_pa,
        spar_k_hoop=spec.structure.spar_k_hoop,
        spar_nu12=spec.structure.spar_nu12,
        spar_sbear_pa=spec.structure.spar_sbear_pa,
        boom_od_m=boom_od,
        boom_thickness_m=spec.structure.boom_thickness_m,
        boom_length_m=spec.structure.boom_length_m,
        boom_g_pa=spec.structure.boom_g_pa,
        boom_sig_pa=spec.structure.boom_sig_pa,
        boom_tau_pa=spec.structure.boom_tau_pa,
        n_ult_applied=n_ult_applied,
        sf_ult=spec.structure.sf_ult,
        flute=spec.cardboard.flute,
        cardboard_d11_nm=cb_d11,
        cardboard_d22_nm=spec.cardboard.d22_nm * cb_scale,
        cardboard_d12_nm=spec.cardboard.d12_nm * cb_scale,
        cardboard_d66_nm=spec.cardboard.d66_nm * cb_scale,
        cardboard_a44_n_per_m=spec.cardboard.a44_n_per_m * cb_scale,
        cardboard_a55_n_per_m=spec.cardboard.a55_n_per_m * cb_scale,
        cardboard_ect_n_per_m=spec.cardboard.ect_n_per_m * cb_scale,
        cardboard_k_hum80_l0=spec.cardboard.k_hum80_l0,
        cardboard_k_hum90_l0=spec.cardboard.k_hum90_l0,
        cardboard_coating_factor=cb_coat,
        dbox_area_factor=spec.cardboard.dbox_area_factor,
        seydel_c_s=spec.cardboard.seydel_c_s,
        d_pin_m=d_pin,
        t_joint_m=t_joint,
        e_edge_m=spec.joints.e_edge_m,
        w_tab_m=spec.joints.w_tab_m,
        n_bolts=spec.joints.n_bolts,
        n_shear=spec.joints.n_shear,
        clearance_ratio=spec.joints.clearance_ratio,
        cfrp_shear_allow_pa=spec.joints.cfrp_shear_allow_pa,
        cfrp_tens_allow_pa=spec.joints.cfrp_tens_allow_pa,
        cfpetg_uts_xy_pa=spec.joints.cfpetg_uts_xy_pa,
        cfpetg_uts_z_pa=spec.joints.cfpetg_uts_z_pa,
        cfpetg_n_lugs=spec.joints.cfpetg_n_lugs,
        cfpetg_lug_area_m2=spec.joints.cfpetg_lug_area_m2,
        landing_load_g=spec.joints.landing_load_g,
        m_root_ult_override=m_root_ovr,
        t_root_ult_override=t_root_ovr,
        v_root_ult_override=v_root_ovr,
        delta_l_ht_gust_n=gust["delta_l_ht_n"],
        l_vt_gust_n=gust["l_vt_n"],
        tail_type=spec.tail.tail_type,
        boom_layout=spec.structure.boom_layout,
        y_boom_m=spec.structure.y_boom_m,
        skin_mode=spec.structure.skin_mode,
        rigid_t_skin_m=rigid_t_skin_m,
        rigid_tau_allow_pa=rigid_tau_allow_pa,
        rigid_e_skin_pa=spec.rigid_skin.E_skin_pa,
        rigid_nu_skin=spec.rigid_skin.nu_skin,
        rigid_dbox_area_factor=spec.rigid_skin.dbox_area_factor,
        fidelity_structures=mode,
        fidelity_cardboard=mode,
        fidelity_joints=mode,
    )

    out_batch: dict[str, Any] = {
        "oew_kg": oew_kg,
        "w_act_kg": w_act,
        "m_boom_kg": m_boom_batch,
        "v_stall_ms": np.asarray(aero["v_stall_ms"], dtype=np.float64),
        "cl_max_eff": np.asarray(aero["cl_max_eff"], dtype=np.float64),
        "cd0": np.asarray(aero["cd0"], dtype=np.float64),
        "cd0_boom": np.asarray(aero["cd0_boom"], dtype=np.float64),
        "oswald_e": np.asarray(aero["oswald_e"], dtype=np.float64),
        "l_over_d": np.asarray(aero["l_over_d"], dtype=np.float64),
        "sm_c1": np.asarray(stab["sm_c1"], dtype=np.float64),
        "sm_c3": np.asarray(stab["sm_c3"], dtype=np.float64),
        "c_n_beta": np.asarray(stab["c_n_beta"], dtype=np.float64),
        "p_el_cruise_w": np.asarray(prop["p_el_cruise_w"], dtype=np.float64),
        "i_sag_pk_a": np.asarray(prop["i_sag_pk_a"], dtype=np.float64),
        "esc_min_a": np.asarray(prop["esc_min_a"], dtype=np.float64),
        "t_real_min": np.asarray(prop["t_real_min"], dtype=np.float64),
        "r_real_km": np.asarray(prop["r_real_km"], dtype=np.float64),
        "voltage_collapse": np.asarray(prop["voltage_collapse"], dtype=bool),
        "m_root_ult_nm": np.asarray(structs["m_root_ult_nm"], dtype=np.float64),
        "t_root_ult_nm": np.asarray(structs["t_root_ult_nm"], dtype=np.float64),
        "sf_spar": np.asarray(structs["sf_spar"], dtype=np.float64),
        "sf_buck": np.asarray(structs["sf_buck"], dtype=np.float64),
        "theta_boom_deg": np.asarray(structs["theta_boom_deg"], dtype=np.float64),
        "sf_boom": np.asarray(structs["sf_boom"], dtype=np.float64),
        "p_cr_garbowski_n_per_m": np.asarray(structs["p_cr_garbowski_n_per_m"], dtype=np.float64),
        "k_hum_env": np.asarray(structs["k_hum_env"], dtype=np.float64),
        "k_hum_ambient": np.asarray(structs.get("k_hum_ambient", structs["k_hum_env"]), dtype=np.float64),
        "sf_skin_80": np.asarray(structs["sf_skin_80"], dtype=np.float64),
        "sf_skin_90": np.asarray(structs["sf_skin_90"], dtype=np.float64),
        "sf_skin_env": np.asarray(structs["sf_skin_env"], dtype=np.float64),
        "sf_skin_ambient": np.asarray(structs.get("sf_skin_ambient", structs["sf_skin_env"]), dtype=np.float64),
        "sf_joints": np.asarray(structs["sf_joints"], dtype=np.float64),
        "f_rail_n": np.asarray(structs["f_rail_n"], dtype=np.float64),
    }
    if structs.get("sf_skin_rigid") is not None:
        out_batch["sf_skin_rigid"] = np.asarray(structs["sf_skin_rigid"], dtype=np.float64)
    if prop.get("oei_thrust_margin") is not None:
        out_batch["oei_thrust_margin"] = np.asarray(prop["oei_thrust_margin"], dtype=np.float64)
    return out_batch


def delta_audit(spec: AircraftSpec, caliber: Literal["limit", "bom"] = "limit") -> dict[str, Any]:
    """Run L0 vs L1 on spec and return structured per-KPI deltas and attributions."""
    b_l0 = solve_single(spec, mode="L0", caliber=caliber)
    b_l1 = solve_single(spec, mode="L1", caliber=caliber)

    rows = [
        ("C_L,max,eff", "-", b_l0.aerodynamics.cl_max_eff, b_l1.aerodynamics.cl_max_eff, "Gap 1: Analytical tail trim download vs flat 0.95"),
        ("V_s", "m/s", b_l0.aerodynamics.v_stall_ms, b_l1.aerodynamics.v_stall_ms, "Gap 1: Propagates trim CL_max,eff"),
        ("S_wet,f", "m^2", b_l0.aerodynamics.swet_f_m2, b_l1.aerodynamics.swet_f_m2, "Gap 2: Dynamic fuselage wetted area vs L0 0.34 m^2"),
        ("C_D0", "-", b_l0.aerodynamics.cd0, b_l1.aerodynamics.cd0, "Gap 2: Dynamic fuselage parasitic drag"),
        ("e (Oswald)", "-", b_l0.aerodynamics.oswald_e, b_l1.aerodynamics.oswald_e, "Gap 3: Nita & Scholz (2012) Eq. 35-42"),
        ("L/D", "-", b_l0.aerodynamics.l_over_d, b_l1.aerodynamics.l_over_d, "Gaps 2-3: Coupled C_D0 + Oswald e"),
        ("x_np", "MAC", b_l0.stability.x_np_mac, b_l1.stability.x_np_mac, "Gap 4: Analytical d_eps/d_alpha + Raymer Fig. 16.14"),
        ("SM_C1", "MAC", b_l0.stability.sm_c1, b_l1.stability.sm_c1, "Gap 4: Neutral point shift"),
        ("C_n_beta", "1/rad", b_l0.stability.c_n_beta, b_l1.stability.c_n_beta, "Gap 4: Raymer Eq. 16.48 sidewash + fuselage"),
        ("C_mq", "1/rad", b_l0.stability.c_mq, b_l1.stability.c_mq, "Gap 4: Analytical pitch damping vs -12.0 placeholder"),
        ("eta_tot", "-", b_l0.propulsion.eta_tot_cruise, b_l1.propulsion.eta_tot_cruise, "Gap 5: Advance-ratio J-curve efficiency"),
        ("t_real", "min", b_l0.propulsion.t_real_min, b_l1.propulsion.t_real_min, "Gap 5: Coupled Traub Eq. 21-25 voltage-drop stepping"),
        ("S_g,asph", "m", b_l0.propulsion.s_g_asph_m, b_l1.propulsion.s_g_asph_m, "Gap 5: J(0.7*V_LOF) thrust + ground-effect drag"),
        ("n_design_ult+", "G", spec.structure.n_lim_pos * spec.structure.sf_ult, b_l1.loads.n_design_ult_pos, "Gap 7: ASTM F3116-24 max(maneuver, gust)"),
        ("M_root,ult", "N*m", b_l0.structures.m_root_ult_nm, b_l1.structures.m_root_ult_nm, "Gap 6-7: Discrete N=40 Schrenk + gust envelope"),
        ("T_root,ult", "N*m", b_l0.structures.t_root_ult_nm, b_l1.structures.t_root_ult_nm, "Gap 6: Spanwise integrated Cm0 + eccentric lift torque"),
        ("SF_spar", "-", b_l0.structures.sf_spar, b_l1.structures.sf_spar, "Gap 6-7: Tsai-Hill under Schrenk + gust loads"),
        ("k_hum,80", "-", b_l0.structures.k_hum_80, b_l1.structures.k_hum_80, "Gap 8: Mrowczynski 2D PCHIP Seydel (BNT_MD*BNT_CD^3)^0.25 (25C, 80% RH) vs L0 0.90"),
        ("k_hum,90", "-", b_l0.structures.k_hum_90, b_l1.structures.k_hum_90, "Gap 8: Mrowczynski 2D PCHIP Seydel (BNT_MD*BNT_CD^3)^0.25 (25C, 90% RH) vs L0 0.43"),
        ("SF_skin,80", "-", b_l0.structures.sf_skin_80, b_l1.structures.sf_skin_80, "Gap 6+8: Coupled T_root and Seydel BNT humidity factor"),
        ("SF_skin,90", "-", b_l0.structures.sf_skin_90, b_l1.structures.sf_skin_90, "Gap 6+8: Coupled T_root and Seydel BNT humidity factor"),
        ("SF_joints", "-", b_l0.structures.sf_joints, b_l1.structures.sf_joints, "Gap 9: Bearing + shear-out + net-tension + CF-PETG XY/Z"),
    ]

    items = []
    for sym, unit, v0, v1, attr in rows:
        delta = v1 - v0
        pct = (delta / v0 * 100.0) if abs(v0) > 1e-12 else 0.0
        items.append(
            {
                "symbol": sym,
                "unit": unit,
                "l0": v0,
                "l1": v1,
                "delta": delta,
                "delta_pct": pct,
                "attribution": attr,
            }
        )

    return {
        "config_name": spec.name,
        "caliber": caliber,
        "l0_bundle": b_l0,
        "l1_bundle": b_l1,
        "items": items,
    }


def render_delta_audit_markdown(
    spec: AircraftSpec,
    out_path: str | Path | None = None,
    caliber: Literal["limit", "bom"] = "limit",
) -> str:
    """Generate L0 vs L1 delta_audit.md report with full attribution and open WARNs."""
    audit = delta_audit(spec, caliber=caliber)
    b0: SolveBundle = audit["l0_bundle"]
    b1: SolveBundle = audit["l1_bundle"]

    lines = [
        f"# L0 vs L1 Engineering Delta Audit — `{spec.name}` ({caliber} caliber)",
        "",
        f"- **Flight Condition**: T = {spec.mission.temperature_c:.1f} °C, alt = {spec.mission.altitude_m:.1f} m, V_cr = {spec.mission.v_cruise_ms:.2f} m/s",
        f"- **Weight Caliber**: `W_act = {b0.mass.w_act_kg:.6f} kg` (`OEW = {b0.mass.oew_kg:.6f} kg`, `MTOW_des = {b0.mass.mtow_des_kg:.6f} kg`)",
        f"- **L0 Hard Redlines**: {'PASS' if b0.redlines.hard_passed else 'OPEN WARNS / FAILS'}",
        f"- **L1 Hard Redlines**: {'PASS' if b1.redlines.hard_passed else 'OPEN WARNS / FAILS'}",
        "",
        "## 1. Per-KPI L0 -> L1 Delta Attribution",
        "",
        "| KPI | Unit | L0 | L1 | Delta | Delta (%) | Attribution |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | :--- |",
    ]
    for it in audit["items"]:
        lines.append(
            f"| `{it['symbol']}` | {it['unit']} | {it['l0']:.6g} | {it['l1']:.6g} | "
            f"{it['delta']:+.6g} | {it['delta_pct']:+.2f}% | {it['attribution']} |"
        )

    lines.extend(
        [
            "",
            "## 2. Open Redline WARNs & Diagnostic Advisories",
            "",
            "### L0 Open WARNs / Fails",
        ]
    )
    if b0.redlines.open_warns or b0.redlines.open_fails:
        for w in [*b0.redlines.open_warns, *b0.redlines.open_fails]:
            lines.append(f"- {w}")
    else:
        lines.append("- None")

    lines.extend(["", "### L1 Open WARNs / Fails"])
    if b1.redlines.open_warns or b1.redlines.open_fails:
        for w in [*b1.redlines.open_warns, *b1.redlines.open_fails]:
            lines.append(f"- {w}")
    else:
        lines.append("- None")

    lines.extend(["", "### L1 Boundary / Extrapolation Warnings"])
    if b1.warnings:
        for pw in b1.warnings:
            lines.append(f"- `{pw.code}` ({pw.subsystem}): {pw.message}")
    else:
        lines.append("- None")

    lines.extend(
        [
            "",
            "## 3. Schrenk 10-Station Quadrature Verification (N_int=40)",
            "",
            f"- `M_root` Simpson: `{b1.loads.schrenk.moment_simpson_nm:.6f} N*m`",
            f"- `M_root` Trapezoid: `{b1.loads.schrenk.moment_trapz_nm:.6f} N*m`",
            f"- Quadrature Residual: `{b1.loads.schrenk.quadrature_diff_pct:.4f}%` (< 0.5% gate)",
            f"- Wing Tip Deflection: `{b1.loads.schrenk.tip_deflection_m * 1000.0:.2f} mm`",
            f"- Wing Twist: `{b1.loads.schrenk.wing_twist_deg:.3f} deg`",
            "",
        ]
    )

    text = "\n".join(lines)
    if out_path is not None:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return text
