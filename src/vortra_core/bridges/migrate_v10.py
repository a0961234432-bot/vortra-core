"""Legacy workbook migration bridge -> Config-as-Code YAML, BOM CSV, and Golden Master JSON."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from vortra_core.exceptions import PhysicsValidationError
from vortra_core.schema.aircraft import (
    AircraftSpec,
    AirfoilSpec,
    BatterySpec,
    BomItem,
    CardboardSpec,
    FidelityConfig,
    FlapSpec,
    FuselageSpec,
    GearSpec,
    JointsSpec,
    MissionRequirements,
    PropulsionSpec,
    ProvenanceTier,
    StructureSpec,
    TailSpec,
    WingSpec,
    save_bom_csv,
)

_CELL_REF_RE = re.compile(r"^'?([^'!]+)'?!\$?([A-Z]+)\$?(\d+)$")


def _sheet_by_prefix(wb: Any, prefix: str) -> Any:
    for name in wb.sheetnames:
        if name.startswith(prefix):
            return wb[name]
    raise PhysicsValidationError(f"Workbook missing sheet with prefix '{prefix}'")


def _read_defined_names(wb: Any) -> dict[str, Any]:
    resolved: dict[str, Any] = {}
    for name, defn in wb.defined_names.items():
        text = defn.attr_text
        if not text:
            continue
        m = _CELL_REF_RE.match(text.strip())
        if not m:
            continue
        sheet_name, col, row = m.group(1), m.group(2), m.group(3)
        if sheet_name in wb.sheetnames:
            val = wb[sheet_name][f"{col}{row}"].value
            resolved[name] = val
    return resolved


def _f(names: dict[str, Any], key: str, default: float | None = None) -> float:
    val = names.get(key, default)
    if val is None:
        raise PhysicsValidationError(f"Missing workbook named range '{key}'")
    return float(val)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def migrate_v10(xlsx_path: str | Path, out_dir: str | Path) -> dict[str, Path]:
    """Migrate a v10-schema design workbook into YAML config, BOM CSV, and Golden Master JSON."""
    src = Path(xlsx_path)
    if not src.exists():
        raise FileNotFoundError(f"Workbook not found: {src}")

    wb = load_workbook(src, data_only=True, read_only=True)
    try:
        nr = _read_defined_names(wb)
        s02 = _sheet_by_prefix(wb, "02_")
        s04 = _sheet_by_prefix(wb, "04_")
        s05 = _sheet_by_prefix(wb, "05_")
        s06 = _sheet_by_prefix(wb, "06_")

        # Parse BOM rows #01..#11 (rows 18..28) and #12 (row 30)
        bom_rows: list[BomItem] = []
        rule_map = {
            "#04": "wing",
            "#05": "spar",
            "#06": "batt",
            "#08": "gear",
            "#09": "boom",
            "#10": "flap",
            "#12": "payload",
        }
        for r_idx in [*range(18, 29), 30]:
            item_id = str(s02[f"G{r_idx}"].value or "").strip()
            if not item_id:
                continue
            category = str(s02[f"H{r_idx}"].value or "").strip()
            name = str(s02[f"I{r_idx}"].value or "").strip()
            est_mass = float(s02[f"K{r_idx}"].value or 0.0)
            meas_raw = s02[f"L{r_idx}"].value
            meas_mass = float(meas_raw) if meas_raw not in (None, "") else None
            x_arm_mm = float(s02[f"O{r_idx}"].value or 0.0)
            rule = rule_map.get(item_id, "fixed")
            prov: ProvenanceTier = "measured" if meas_mass is not None else "assumed"
            bom_rows.append(
                BomItem(
                    item_id=item_id,
                    category=category,
                    name=name,
                    est_mass_kg=est_mass,
                    measured_mass_kg=meas_mass,
                    x_arm_m=x_arm_mm / 1000.0,
                    formula_rule=rule,
                    provenance=prov,
                )
            )

        airfoil_name = str(s02["I7"].value or "default_airfoil").strip()
        flap_name = str(s02["I8"].value or "none").strip()
        gear_name = str(s02["I9"].value or "taildragger_faired").strip()
        batt_name = str(s02["I10"].value or "6S2P").strip()
        prop_name = str(s02["I11"].value or "16x10").strip()
        tail_af_name = str(s02["I13"].value or "NACA 0009").strip()
        payload_kg = float(s02["K30"].value or 3.0)
        payload_x_m = float(s02["O30"].value or 460.0) / 1000.0

        provenance: dict[str, ProvenanceTier] = {
            "wing.span_m": "measured",
            "wing.aspect_ratio": "measured",
            "wing.taper_ratio": "measured",
            "airfoil.cl_max_2d": "literature",
            "airfoil.f_rough": "literature",
            "battery.dcir_ohm": "assumed",
            "battery.peukert_n": "literature",
            "cardboard.d11_nm": "literature",
            "cardboard.d22_nm": "literature",
            "cardboard.coating_factor": "assumed",
            "structure.spar_xc_pa": "literature",
            "joints.d_pin_m": "measured",
        }

        i6_val = str(s02["I6"].value or "")
        caliber_mode = "limit" if "上限" in i6_val or "8.00" in i6_val else "bom"

        spec = AircraftSpec(
            name="a4",
            description="Migrated baseline configuration from v10 workbook",
            mission=MissionRequirements(
                v_stall_req_ms=_f(nr, "INP_Vs_req"),
                v_cruise_ms=_f(nr, "INP_Vcr"),
                v_dive_ratio=_f(nr, "INP_VD_rat"),
                oew_max_kg=_f(nr, "INP_OEW_max"),
                mtow_limit_kg=_f(nr, "INP_MTOW_lim"),
                endurance_req_min=_f(nr, "INP_t_req"),
                roc_target_ms=_f(nr, "INP_ROCtgt"),
                caliber_mode=caliber_mode,  # type: ignore[arg-type]
                payload_kg=payload_kg,
                payload_x_m=payload_x_m,
                temperature_c=25.0,
                altitude_m=0.0,
                relative_humidity_pct=50.0,
            ),
            wing=WingSpec(
                span_m=_f(nr, "INP_b"),
                aspect_ratio=_f(nr, "INP_AR"),
                taper_ratio=_f(nr, "INP_lam"),
                sweep_qc_deg=0.0,
                ht_ratio=_f(nr, "INP_ht_rat"),
                eff_mask_m=_f(nr, "INP_mask"),
                delta_alpha_nl_deg=_f(nr, "INP_dalp"),
                rib_spacing_m=_f(nr, "INP_brib") / 1000.0,
                x_spar_m=_f(nr, "INP_Xspar") / 1000.0,
                y_batt_m=_f(nr, "INP_ybatt"),
            ),
            airfoil=AirfoilSpec(
                name=airfoil_name,
                thickness_ratio=_f(nr, "AF_tc"),
                max_thickness_xc=_f(nr, "AF_xcm"),
                cl_max_2d=_f(nr, "AF_Clmax2D"),
                cm0=_f(nr, "AF_Cm0"),
                alpha_0l_deg=_f(nr, "AF_alpha0L"),
                eta_af=_f(nr, "AF_eta"),
                f_rough=_f(nr, "RAG_f_rough"),
            ),
            flap=FlapSpec(
                name=flap_name,
                delta_cl_max=_f(nr, "FLAP_dCL"),
                mass_kg=_f(nr, "FLAP_mass"),
                extra_servos=0,
                delta_cd0=_f(nr, "FLAP_dCD0"),
            ),
            fuselage=FuselageSpec(
                width_m=_f(nr, "INP_Wf"),
                height_m=_f(nr, "INP_Hf"),
                length_m=_f(nr, "INP_Lfus"),
                shape="box_tapered",
                k_taper=0.885,
                k_taper_side=0.85,
                swet_l0_m2=0.34,
                cd_misc=_f(nr, "INP_CDmisc"),
            ),
            tail=TailSpec(
                arm_h_m=_f(nr, "INP_lh"),
                arm_v_m=_f(nr, "INP_lh"),
                volume_h=_f(nr, "INP_VH"),
                volume_v=_f(nr, "INP_VV"),
                ar_h=_f(nr, "INP_ARh"),
                ar_v=_f(nr, "INP_ARv"),
                eta_h=_f(nr, "INP_etah"),
                airfoil_name=tail_af_name,
                tc_ratio=_f(nr, "TAIL_tc"),
                eta_af_t=_f(nr, "TAIL_eta"),
                cd_t=_f(nr, "TAIL_Cd"),
            ),
            gear=GearSpec(
                name=gear_name,
                dq_m2=_f(nr, "GEAR_dq"),
                mass_kg=_f(nr, "GEAR_mass"),
                mu_asphalt=_f(nr, "GEAR_mu_a"),
                mu_grass=_f(nr, "GEAR_mu_g"),
                x_main_m=_f(nr, "INP_Xmain") / 1000.0,
                z_cg_m=_f(nr, "INP_Zcg") / 1000.0,
            ),
            propulsion=PropulsionSpec(
                prop_name=prop_name,
                diameter_m=_f(nr, "PROP_D") * 0.0254,
                pitch_m=_f(nr, "PROP_P") * 0.0254,
                eta_p=_f(nr, "PROP_etap"),
                eta_em=_f(nr, "PROP_etaem"),
                static_thrust_n=_f(nr, "PROP_T0"),
                rpm_nominal=6500.0,
                avionics_power_w=_f(nr, "INP_Pav"),
                servo_stall_power_w=48.0,
                go_around_thrust_factor=0.75,
            ),
            battery=BatterySpec(
                name=batt_name,
                capacity_ah=_f(nr, "BATT_C"),
                nominal_voltage_v=_f(nr, "BATT_V"),
                V_0_v=_f(nr, "BATT_V"),
                k_1_v_per_ah=None,
                V_cutoff_v=18.0,
                mass_kg=_f(nr, "BATT_mass"),
                i_max_a=_f(nr, "BATT_Imax"),
                dcir_ohm=_f(nr, "BATT_DCIR") / 1000.0,
                peukert_n=_f(nr, "BATT_n"),
                peukert_rt_h=_f(nr, "RAG_peuk_Rt"),
                dod=_f(nr, "INP_DoD"),
                go_around_ocv_v=21.0,
            ),
            structure=StructureSpec(
                spar_od_m=_f(nr, "INP_ODspar") / 1000.0,
                spar_thickness_m=_f(nr, "INP_tspar") / 1000.0,
                spar_e_pa=_f(nr, "INP_Espar") * 1.0e9,
                spar_rho_kg_m3=_f(nr, "INP_rhospar"),
                spar_xc_pa=_f(nr, "RAG_CFRP_Xc") * 1.0e6,
                spar_s_pa=_f(nr, "RAG_CFRP_S") * 1.0e6,
                spar_k_hoop=_f(nr, "RAG_CFRP_k_hoop"),
                spar_nu12=_f(nr, "RAG_CFRP_nu12"),
                spar_sbear_pa=_f(nr, "RAG_CFRP_sbear") * 1.0e6,
                boom_od_m=_f(nr, "INP_ODboom") / 1000.0,
                boom_thickness_m=_f(nr, "INP_tboom") / 1000.0,
                boom_length_m=_f(nr, "INP_Lboom"),
                boom_g_pa=_f(nr, "BOOM_G") * 1.0e9,
                boom_e_pa=_f(nr, "BOOM_Ex") * 1.0e9,
                boom_sig_pa=_f(nr, "BOOM_sig") * 1.0e6,
                boom_tau_pa=_f(nr, "BOOM_tau") * 1.0e6,
                boom_sbear_pa=_f(nr, "BOOM_sbear") * 1.0e6,
                boom_rho_kg_m3=_f(nr, "BOOM_rho"),
                n_lim_pos=_f(nr, "RAG_n_lim"),
                n_lim_neg=_f(nr, "RAG_n_neg"),
                sf_ult=_f(nr, "RAG_SF_ult"),
            ),
            cardboard=CardboardSpec(
                flute="B",
                thickness_m=2.85e-3,
                d11_nm=_f(nr, "RAG_P_D11") / 1000.0,
                d22_nm=_f(nr, "RAG_P_D22") / 1000.0,
                d12_nm=0.7175,
                d66_nm=0.6022,
                a44_n_per_m=16.81e3,
                a55_n_per_m=54.77e3,
                ect_n_per_m=5.72e3,
                k_hum80_l0=_f(nr, "RAG_k_hum80"),
                k_hum90_l0=_f(nr, "RAG_k_hum90"),
                coating_factor=1.0,
            ),
            joints=JointsSpec(
                d_pin_m=_f(nr, "INP_Dpin") / 1000.0,
                t_joint_m=_f(nr, "INP_tspar") / 1000.0,
                e_edge_m=0.018,
                w_tab_m=0.036,
                n_bolts=2,
                n_shear=2,
                clearance_ratio=_f(nr, "RAG_bear_clr"),
                cfrp_shear_allow_pa=_f(nr, "RAG_CFRP_S") * 1.0e6,
                cfrp_tens_allow_pa=450.0e6,
                cfpetg_uts_xy_pa=_f(nr, "RAG_CFPETG_XY") * 1.0e6,
                cfpetg_uts_z_pa=_f(nr, "RAG_CFPETG_Z") * 1.0e6,
                cfpetg_n_lugs=4,
                cfpetg_lug_area_m2=96.0e-6,
                landing_load_g=6.0,
                rail_limit_n=300.0,
            ),
            bom_items=bom_rows,
            bom_csv="../bom/a4_bom.csv",
            fidelity=FidelityConfig.uniform("L1"),
            provenance=provenance,
        )

        # Extract Golden Master reference snapshot for both weight calibers
        rho25 = _f(nr, "RAG_rho25")
        g_val = _f(nr, "RAG_g")
        s_w = _f(nr, "AERO_Sw")
        v_cr = _f(nr, "INP_Vcr")
        q_cr = 0.5 * rho25 * (v_cr**2)
        mtow_bom = _f(nr, "INP_MTOW_bom")
        d_des = float(s06["J6"].value)
        cl_des = (mtow_bom * g_val) / (q_cr * s_w)
        cd_des = d_des / (q_cr * s_w)

        golden = {
            "source_sha256": _sha256_file(src),
            "tolerance_rel": 0.001,
            "invariant": {
                "s_w_m2": _f(nr, "AERO_Sw"),
                "c_r_m": _f(nr, "AERO_cr"),
                "c_t_m": _f(nr, "AERO_ct"),
                "mac_m": _f(nr, "AERO_MAC"),
                "h_eff_r_mm": _f(nr, "AERO_heff_r"),
                "h_eff_t_mm": _f(nr, "AERO_heff_t"),
                "s_h_m2": _f(nr, "AERO_Sh"),
                "s_v_m2": _f(nr, "AERO_Sv"),
                "m_wing_kg": _f(nr, "BOM_m_wing"),
                "m_spar_kg": _f(nr, "BOM_m_spar"),
                "m_boom_kg": _f(nr, "BOM_m_boom"),
                "oew_kg": _f(nr, "BOM_OEW"),
                "mtow_des_kg": mtow_bom,
                "cg_c1_mm": _f(nr, "BOM_CG_C1"),
                "cg_c3_mm": _f(nr, "BOM_CG_C3"),
                "cl_max_eff": _f(nr, "AERO_CLmax"),
                "cd0": _f(nr, "AERO_CD0"),
                "oswald_e": _f(nr, "AERO_e"),
                "x_np_mac": _f(nr, "AERO_xnp"),
                "sm_c1": _f(nr, "AERO_SMC1"),
                "sm_c3": _f(nr, "AERO_SMC3"),
                "c_n_beta": _f(nr, "AERO_Cnb"),
            },
            "limit_8kg": {
                "w_act_kg": _f(nr, "INP_W_act"),
                "v_stall_ms": _f(nr, "AERO_Vs8"),
                "v_lof_ms": _f(nr, "AERO_VLOF"),
                "cl_cruise": _f(nr, "AERO_CL8"),
                "cd_cruise": _f(nr, "AERO_CD8"),
                "l_over_d": _f(nr, "AERO_LD8"),
                "p_el_cruise_w": _f(nr, "AERO_Pel8"),
                "i_cruise_a": _f(nr, "AERO_Icr8"),
                "t_real_min": _f(nr, "AERO_t8"),
                "r_real_km": _f(nr, "AERO_R8"),
                "s_g_asph_m": _f(nr, "AERO_Sgasph"),
                "s_g_grass_m": _f(nr, "AERO_Sggrass"),
                "m_root_ult_nm": _f(nr, "STR_Mroot"),
                "t_root_ult_nm": _f(nr, "STR_Troot"),
                "sigma_spar_mpa": _f(nr, "STR_sig_sp"),
                "tau_spar_mpa": _f(nr, "STR_tau_sp"),
                "sf_spar": _f(nr, "STR_SF_spar"),
                "sf_buck": _f(nr, "STR_SF_buck"),
                "theta_boom_deg": _f(nr, "STR_th_boom"),
                "sf_boom": _f(nr, "STR_SF_boom"),
                "q_ult_n_per_m": _f(nr, "STR_qult"),
                "n_xy_cr_dry_n_per_m": _f(nr, "STR_Nxy_dry"),
                "sf_skin_80": _f(nr, "STR_SF_sk80"),
                "sf_skin_90": _f(nr, "STR_SF_sk90"),
                "sf_bear": _f(nr, "STR_SF_bear"),
                "sf_petg_xy": _f(nr, "STR_SF_pxy"),
                "sf_petg_z": _f(nr, "STR_SF_pz"),
                "f_rail_n": _f(nr, "STR_Frail"),
                "i_sag_pk_a": _f(nr, "PWR_Isag"),
                "esc_min_a": _f(nr, "PWR_ESC"),
                "v_stall_s2_ms": _f(nr, "RT_Vs_S2"),
            },
            "bom_des": {
                "w_act_kg": mtow_bom,
                "v_stall_ms": _f(nr, "AERO_Vs_des"),
                "cl_cruise": cl_des,
                "cd_cruise": cd_des,
                "l_over_d": cl_des / cd_des,
                "p_el_cruise_w": float(s06["K6"].value),
                "t_real_min": _f(nr, "AERO_tdes"),
                "roc_s0_ms": float(s06["M6"].value),
            },
            "expected_open_warns": ["SF_skin,90", "I_sag,pk", "V_s,S2"],
            "speed_sweep_8kg": [
                {
                    "v_ms": float(s04[f"A{r}"].value),
                    "p_el_w": float(s04[f"G{r}"].value),
                    "t_real_min": float(s04[f"I{r}"].value),
                }
                for r in range(48, 57)
            ],
            "vn_points_8kg": [
                {
                    "v_ms": float(s05[f"B{r}"].value),
                    "n_lim_pos": float(s05[f"C{r}"].value),
                    "n_ult_pos": float(s05[f"D{r}"].value),
                }
                for r in range(31, 37)
            ],
        }
    finally:
        wb.close()

    out = Path(out_dir)
    yaml_path = out / "configs" / "a4.yaml"
    bom_path = out / "bom" / "a4_bom.csv"
    golden_path = out / "tests" / "golden_v10_0_1.json"

    # Keep YAML lean by referencing bom_csv instead of duplicating bom_items inline
    spec_yaml = spec.model_copy(update={"bom_items": []})
    spec_yaml.to_yaml(yaml_path)
    save_bom_csv(bom_rows, bom_path)
    golden_path.parent.mkdir(parents=True, exist_ok=True)
    golden_path.write_text(json.dumps(golden, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "config_yaml": yaml_path,
        "bom_csv": bom_path,
        "golden_json": golden_path,
    }
