"""Multi-sheet Excel audit workbook exporter with live formulas, charts, and Gate3_Exchange."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference, ScatterChart, Series
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from vortra_core.analysis.matrix import ComparisonMatrix, compare_configs, run_redteam_scenarios
from vortra_core.analysis.montecarlo import MonteCarloSummary, run_monte_carlo
from vortra_core.calibration.store import Gate3LogEntry, Gate3Status
from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics.solver import solve_single
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel
from vortra_core.schema.redlines import RedlineCheck
from vortra_core.schema.results import SolveBundle

GATE3_EXCHANGE_COLUMNS: tuple[str, ...] = (
    "entry_id",
    "id",
    "timestamp_utc",
    "config_id",
    "subsystem",
    "kpi",
    "predicted",
    "measured",
    "unit",
    "tolerance_spec",
    "status",
    "k_cal",
    "operator",
    "notes",
)

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_SUBHEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_BOLD_FONT = Font(name="Calibri", size=11, bold=True)
_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1F4E78")


def _style_header_row(ws: object, row_idx: int, n_cols: int) -> None:
    for c_idx in range(1, n_cols + 1):
        cell = ws.cell(row=row_idx, column=c_idx)  # type: ignore[attr-defined]
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _auto_fit_columns(ws: object, max_width: int = 38) -> None:
    for col in ws.columns:  # type: ignore[attr-defined]
        col_letter = get_column_letter(col[0].column)
        longest = 10
        for cell in col:
            val = cell.value
            if val is None:
                continue
            text = str(val)
            if text.startswith("="):
                continue
            longest = max(longest, len(text) + 2)
        ws.column_dimensions[col_letter].width = min(longest, max_width)  # type: ignore[attr-defined]


def _extract_rule_bounds(chk: RedlineCheck) -> tuple[str, float | None, float | None]:
    th = chk.threshold.strip()
    if th.startswith("<="):
        return "<=", None, float(th[2:].strip())
    if th.startswith(">="):
        return ">=", float(th[2:].strip()), None
    if th.startswith("[") and th.endswith("]") and "," in th:
        lo_s, hi_s = th[1:-1].split(",", 1)
        return "band", float(lo_s.strip()), float(hi_s.strip())
    return "info", None, None


def _build_default_gate3_entries(spec: AircraftSpec, bundle: SolveBundle) -> list[Gate3LogEntry]:
    is_tailless = spec.tail.tail_type == "tailless"
    is_rigid_skin = spec.structure.skin_mode == "composite_or_rigid"
    sm_c1_lo, sm_c1_hi = (0.05, 0.12) if is_tailless else (0.08, 0.15)
    sm_c3_lo, sm_c3_hi = (0.05, 0.15) if is_tailless else (0.08, 0.18)

    specs: list[tuple[str, str, str, float, str, str, bool]] = [
        (
            "G3-01",
            "aerodynamics",
            "v_stall_ms",
            bundle.aerodynamics.v_stall_ms,
            "m/s",
            f"<= {spec.mission.v_stall_req_ms}",
            bundle.aerodynamics.v_stall_ms <= spec.mission.v_stall_req_ms,
        ),
        (
            "G3-02",
            "aerodynamics",
            "cl_max_eff",
            bundle.aerodynamics.cl_max_eff,
            "-",
            ">= 1.0",
            bundle.aerodynamics.cl_max_eff >= 1.0,
        ),
        (
            "G3-03",
            "aerodynamics",
            "cd0",
            bundle.aerodynamics.cd0,
            "-",
            "<= 0.032",
            bundle.aerodynamics.cd0 <= 0.032,
        ),
        (
            "G3-04",
            "aerodynamics",
            "l_over_d",
            bundle.aerodynamics.l_over_d,
            "-",
            ">= 10.0",
            bundle.aerodynamics.l_over_d >= 10.0,
        ),
        (
            "G3-05",
            "stability",
            "sm_c1",
            bundle.stability.sm_c1,
            "MAC",
            f"[{sm_c1_lo}, {sm_c1_hi}]",
            sm_c1_lo <= bundle.stability.sm_c1 <= sm_c1_hi,
        ),
        (
            "G3-06",
            "stability",
            "sm_c3",
            bundle.stability.sm_c3,
            "MAC",
            f"[{sm_c3_lo}, {sm_c3_hi}]",
            sm_c3_lo <= bundle.stability.sm_c3 <= sm_c3_hi,
        ),
        (
            "G3-07",
            "propulsion",
            "p_el_cruise_w",
            bundle.propulsion.p_el_cruise_w,
            "W",
            "<= 300.0",
            bundle.propulsion.p_el_cruise_w <= 300.0,
        ),
        (
            "G3-08",
            "propulsion",
            "t_real_min",
            bundle.propulsion.t_real_min,
            "min",
            f">= {spec.mission.endurance_req_min}",
            bundle.propulsion.t_real_min >= spec.mission.endurance_req_min,
        ),
        (
            "G3-09",
            "structures",
            "sf_spar",
            bundle.structures.sf_spar,
            "-",
            ">= 2.0",
            bundle.structures.sf_spar >= 2.0,
        ),
        (
            "G3-10",
            "structures",
            "sf_buck",
            bundle.structures.sf_buck,
            "-",
            ">= 1.5",
            bundle.structures.sf_buck >= 1.5,
        ),
    ]
    if not is_tailless:
        specs.append(
            (
                "G3-11",
                "structures",
                "theta_boom_deg",
                bundle.structures.theta_boom_deg,
                "deg",
                "<= 2.0",
                bundle.structures.theta_boom_deg <= 2.0,
            )
        )
    if is_rigid_skin:
        sf_rigid = (
            bundle.structures.sf_skin_rigid
            if bundle.structures.sf_skin_rigid is not None
            else bundle.structures.sf_skin_80
        )
        specs.append(
            (
                "G3-12",
                "structures",
                "sf_skin_rigid",
                sf_rigid,
                "-",
                ">= 2.0",
                sf_rigid >= 2.0,
            )
        )
    else:
        specs.extend(
            [
                (
                    "G3-12",
                    "cardboard",
                    "sf_skin_80",
                    bundle.structures.sf_skin_80,
                    "-",
                    ">= 2.0",
                    bundle.structures.sf_skin_80 >= 2.0,
                ),
                (
                    "G3-13",
                    "cardboard",
                    "sf_skin_90",
                    bundle.structures.sf_skin_90,
                    "-",
                    ">= 2.0",
                    bundle.structures.sf_skin_90 >= 2.0,
                ),
            ]
        )
    specs.append(
        (
            "G3-14",
            "joints",
            "sf_joints",
            bundle.structures.sf_joints,
            "-",
            ">= 2.0",
            bundle.structures.sf_joints >= 2.0,
        )
    )
    out: list[Gate3LogEntry] = []
    for cid, sub, kpi, pred, unit, tol, ok in specs:
        status: Gate3Status = "GREEN" if ok else "YELLOW"
        out.append(
            Gate3LogEntry(
                id=cid,
                config_id=spec.name,
                subsystem=sub,
                kpi=kpi,
                predicted=float(pred),
                measured=float(pred),
                unit=unit,
                tolerance_spec=tol,
                status=status,
                k_cal=1.0,
                operator="vortra-core",
                notes="Baseline predicted Gate 3 exchange placeholder",
            )
        )
    return out


def _populate_kpi_sheet(wb: Workbook, spec: AircraftSpec, bundle: SolveBundle) -> None:
    ws = wb.active
    assert ws is not None
    ws.title = "01_KPI_Summary"

    ws["A1"] = f"vortra-core Engineering Audit — {spec.name}"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = "Caliber"
    ws["B2"] = bundle.caliber
    ws["C2"] = "W_act (kg)"
    ws["D2"] = float(bundle.mass.w_act_kg)
    ws["E2"] = "OEW (kg)"
    ws["F2"] = float(bundle.mass.oew_kg)
    ws["G2"] = "Taint (%)"
    ws["H2"] = float(bundle.taint_pct) if bundle.taint_pct is not None else 0.0
    ws["A3"] = "Tail Type"
    ws["B3"] = spec.tail.tail_type
    ws["C3"] = "Boom Layout"
    ws["D3"] = spec.structure.boom_layout
    ws["E3"] = "Skin Mode"
    ws["F3"] = spec.structure.skin_mode
    ws["G3"] = "Motors"
    ws["H3"] = int(spec.propulsion.n_motors)
    if spec.propulsion.n_motors >= 2 and bundle.propulsion.oei_thrust_margin is not None:
        ws["I3"] = "OEI Margin"
        ws["J3"] = float(bundle.propulsion.oei_thrust_margin)

    headers = [
        "Tier",
        "Symbol",
        "Name",
        "Value",
        "Unit",
        "Rule",
        "Limit_Low",
        "Limit_High",
        "Status",
        "Margin",
    ]
    header_row = 7
    for c_idx, h in enumerate(headers, start=1):
        ws.cell(row=header_row, column=c_idx, value=h)
    _style_header_row(ws, header_row, len(headers))

    checks = [*bundle.redlines.hard_checks, *bundle.redlines.diagnostic_checks]
    start_row = header_row + 1
    for offset, chk in enumerate(checks):
        r = start_row + offset
        rule, lo, hi = _extract_rule_bounds(chk)
        ws.cell(row=r, column=1, value=chk.tier)
        ws.cell(row=r, column=2, value=chk.symbol)
        ws.cell(row=r, column=3, value=chk.name)
        ws.cell(row=r, column=4, value=float(chk.value))
        ws.cell(row=r, column=5, value=chk.unit)
        ws.cell(row=r, column=6, value=rule)
        ws.cell(row=r, column=7, value=lo)
        ws.cell(row=r, column=8, value=hi)

        fail_status = (
            "WARN"
            if (
                chk.tier == "diagnostic"
                or chk.symbol in {"SF_skin,90", "I_sag,pk"}
                or (not chk.passed and chk.status == "WARN")
            )
            else "FAIL"
        )
        if chk.status == "N/A":
            ws.cell(row=r, column=9, value="N/A")
            ws.cell(row=r, column=10, value=0.0)
        elif rule == "<=":
            ws.cell(row=r, column=9, value=f'=IF(D{r}<=H{r},"PASS","{fail_status}")')
            ws.cell(row=r, column=10, value=f"=H{r}-D{r}")
        elif rule == ">=":
            ws.cell(row=r, column=9, value=f'=IF(D{r}>=G{r},"PASS","{fail_status}")')
            ws.cell(row=r, column=10, value=f"=D{r}-G{r}")
        elif rule == "band":
            ws.cell(row=r, column=9, value=f'=IF(AND(D{r}>=G{r},D{r}<=H{r}),"PASS","{fail_status}")')
            ws.cell(row=r, column=10, value=f"=MIN(D{r}-G{r},H{r}-D{r})")
        else:
            ws.cell(row=r, column=9, value=chk.status)
            ws.cell(row=r, column=10, value=float(chk.margin))

    end_row = start_row + len(checks) - 1

    ws["A4"] = "Total Checks"
    ws["B4"] = f"=COUNTA(B{start_row}:B{end_row})"
    ws["C4"] = "Pass Count"
    ws["D4"] = f'=COUNTIF(I{start_row}:I{end_row},"PASS")'
    ws["E4"] = "Open Warn/Fail"
    ws["F4"] = f'=COUNTIF(I{start_row}:I{end_row},"FAIL")+COUNTIF(I{start_row}:I{end_row},"WARN")'
    ws["G4"] = "Min Margin"
    ws["H4"] = f"=MIN(J{start_row}:J{end_row})"
    for cell_ref in ("A4", "C4", "E4", "G4"):
        ws[cell_ref].font = _BOLD_FONT

    # Key safety-factor comparison chart from structural rows (excluding N/A rows)
    sf_symbols = {"SF_spar", "SF_buck", "SF_boom", "SF_skin,80", "SF_skin,90", "SF_skin,rigid", "SF_joints"}
    sf_rows = [
        start_row + i
        for i, chk in enumerate(checks)
        if chk.symbol in sf_symbols and chk.status != "N/A"
    ]
    if sf_rows:
        sf_first, sf_last = min(sf_rows), max(sf_rows)
        chart = BarChart()
        chart.type = "col"
        chart.title = "Structural Safety Factors vs Threshold"
        chart.y_axis.title = "Safety Factor [-]"
        data_ref = Reference(ws, min_col=4, min_row=header_row, max_row=sf_last)
        # Build clean contiguous helper block below table for chart accuracy
        helper_hdr = end_row + 3
        ws.cell(row=helper_hdr, column=1, value="SF Metric")
        ws.cell(row=helper_hdr, column=2, value="Achieved")
        ws.cell(row=helper_hdr, column=3, value="Required")
        _style_header_row(ws, helper_hdr, 3)
        for idx, src_r in enumerate(sf_rows, start=1):
            hr = helper_hdr + idx
            ws.cell(row=hr, column=1, value=f"=B{src_r}")
            ws.cell(row=hr, column=2, value=f"=D{src_r}")
            ws.cell(row=hr, column=3, value=f"=G{src_r}")
        helper_end = helper_hdr + len(sf_rows)
        data_ref = Reference(ws, min_col=2, max_col=3, min_row=helper_hdr, max_row=helper_end)
        cats_ref = Reference(ws, min_col=1, min_row=helper_hdr + 1, max_row=helper_end)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.width = 16
        chart.height = 10
        ws.add_chart(chart, "L4")
        _ = sf_first

    _auto_fit_columns(ws)


def _populate_matrix_sheet(wb: Workbook, matrix: ComparisonMatrix) -> None:
    ws = wb.create_sheet("02_MultiConfig_Matrix")
    ws["A1"] = f"Multi-Configuration Comparison Matrix ({matrix.mode} | {matrix.caliber})"
    ws["A1"].font = _TITLE_FONT

    headers = [
        "Config",
        "OEW (kg)",
        "W_act (kg)",
        "AR",
        "S_w (m^2)",
        "V_s (m/s)",
        "L/D",
        "SM_C1 (%)",
        "t_real (min)",
        "SF_spar",
        "SF_skin_80",
        "Taint (%)",
        "Hard Passed",
    ]
    hdr_row = 3
    for c_idx, h in enumerate(headers, start=1):
        ws.cell(row=hdr_row, column=c_idx, value=h)
    _style_header_row(ws, hdr_row, len(headers))

    start_r = hdr_row + 1
    for i, row in enumerate(matrix.rows):
        r = start_r + i
        ws.cell(row=r, column=1, value=row.config_name)
        ws.cell(row=r, column=2, value=float(row.oew_kg))
        ws.cell(row=r, column=3, value=float(row.w_act_kg))
        ws.cell(row=r, column=4, value=float(row.aspect_ratio))
        ws.cell(row=r, column=5, value=float(row.s_w_m2))
        ws.cell(row=r, column=6, value=float(row.v_stall_ms))
        ws.cell(row=r, column=7, value=float(row.l_over_d))
        ws.cell(row=r, column=8, value=float(row.sm_c1 * 100.0))
        ws.cell(row=r, column=9, value=float(row.t_real_min))
        ws.cell(row=r, column=10, value=float(row.sf_spar))
        ws.cell(row=r, column=11, value=float(row.sf_skin_80))
        ws.cell(row=r, column=12, value=float(row.taint_pct) if row.taint_pct is not None else 0.0)
        ws.cell(row=r, column=13, value="PASS" if row.hard_passed else "FAIL")

    end_r = start_r + len(matrix.rows) - 1
    avg_r = end_r + 1
    min_r = end_r + 2
    max_r = end_r + 3
    ws.cell(row=avg_r, column=1, value="AVERAGE").font = _BOLD_FONT
    ws.cell(row=min_r, column=1, value="MIN").font = _BOLD_FONT
    ws.cell(row=max_r, column=1, value="MAX").font = _BOLD_FONT
    for c_idx in range(2, 13):
        col_let = get_column_letter(c_idx)
        ws.cell(row=avg_r, column=c_idx, value=f"=AVERAGE({col_let}{start_r}:{col_let}{end_r})")
        ws.cell(row=min_r, column=c_idx, value=f"=MIN({col_let}{start_r}:{col_let}{end_r})")
        ws.cell(row=max_r, column=c_idx, value=f"=MAX({col_let}{start_r}:{col_let}{end_r})")
    ws.cell(row=avg_r, column=13, value=f'=COUNTIF(M{start_r}:M{end_r},"PASS")')

    chart = BarChart()
    chart.type = "col"
    chart.title = "Config Endurance (min) & L/D"
    data_ref = Reference(ws, min_col=9, max_col=9, min_row=hdr_row, max_row=end_r)
    cats_ref = Reference(ws, min_col=1, min_row=start_r, max_row=end_r)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    chart.width = 14
    chart.height = 9
    anchor_row = max_r + 2
    ws.add_chart(chart, f"B{anchor_row}")

    _auto_fit_columns(ws)


def _populate_schrenk_vn_sheet(wb: Workbook, bundle: SolveBundle) -> None:
    ws = wb.create_sheet("03_Schrenk_Vn")
    ws["A1"] = "Schrenk 10-Station Spanwise Loads & ASTM F3116-24 V-n Envelope"
    ws["A1"].font = _TITLE_FONT

    sch = bundle.loads.schrenk
    s_headers = ["Station y (m)", "c_Schrenk (m)", "Shear V(y) (N)", "Moment M(y) (N*m)"]
    for c_idx, h in enumerate(s_headers, start=1):
        ws.cell(row=3, column=c_idx, value=h)
    _style_header_row(ws, 3, len(s_headers))

    s_start = 4
    n_pts = len(sch.y_stations_m)
    for i in range(n_pts):
        r = s_start + i
        ws.cell(row=r, column=1, value=float(sch.y_stations_m[i]))
        ws.cell(row=r, column=2, value=float(sch.c_schrenk_m[i]))
        ws.cell(row=r, column=3, value=float(sch.shear_n[i]))
        ws.cell(row=r, column=4, value=float(sch.moment_nm[i]))

    s_end = s_start + n_pts - 1
    tot_r = s_end + 1
    ws.cell(row=tot_r, column=1, value="MAX / ROOT").font = _BOLD_FONT
    ws.cell(row=tot_r, column=2, value=f"=MAX(B{s_start}:B{s_end})")
    ws.cell(row=tot_r, column=3, value=f"=MAX(C{s_start}:C{s_end})")
    ws.cell(row=tot_r, column=4, value=f"=MAX(D{s_start}:D{s_end})")

    ws.cell(row=tot_r + 1, column=1, value="Quadrature Diff (%)").font = _BOLD_FONT
    ws.cell(row=tot_r + 1, column=2, value=float(sch.quadrature_diff_pct))
    ws.cell(row=tot_r + 1, column=3, value="Tip Deflection (mm)").font = _BOLD_FONT
    ws.cell(row=tot_r + 1, column=4, value=float(sch.tip_deflection_m * 1000.0))

    # V-n table in columns F..K
    vn_headers = ["Point", "V_EAS (m/s)", "n_limit (+)", "n_ult (+)", "n_limit (-)", "n_ult (-)"]
    for offset, h in enumerate(vn_headers):
        ws.cell(row=3, column=6 + offset, value=h)
    _style_header_row(ws, 3, 11)
    # Restore col 5 spacer styling cleanly
    ws.cell(row=3, column=5, value="").fill = PatternFill(fill_type=None)

    vn_pts = bundle.loads.vn_points
    v_start = 4
    for i, pt in enumerate(vn_pts):
        r = v_start + i
        ws.cell(row=r, column=6, value=pt.label)
        ws.cell(row=r, column=7, value=float(pt.v_eas_ms))
        ws.cell(row=r, column=8, value=float(pt.n_limit_pos))
        ws.cell(row=r, column=9, value=float(pt.n_ult_pos))
        ws.cell(row=r, column=10, value=float(pt.n_limit_neg))
        ws.cell(row=r, column=11, value=float(pt.n_ult_neg))
    v_end = v_start + len(vn_pts) - 1
    v_sum_r = v_end + 1
    ws.cell(row=v_sum_r, column=6, value="ENVELOPE EXTREMA").font = _BOLD_FONT
    ws.cell(row=v_sum_r, column=7, value=f"=MAX(G{v_start}:G{v_end})")
    ws.cell(row=v_sum_r, column=8, value=f"=MAX(H{v_start}:H{v_end})")
    ws.cell(row=v_sum_r, column=9, value=f"=MAX(I{v_start}:I{v_end})")
    ws.cell(row=v_sum_r, column=10, value=f"=MIN(J{v_start}:J{v_end})")
    ws.cell(row=v_sum_r, column=11, value=f"=MIN(K{v_start}:K{v_end})")

    # Chart 1: Schrenk shear & moment
    chart_row = max(tot_r + 3, v_sum_r + 3)
    c_sch = LineChart()
    c_sch.title = "Schrenk Spanwise Shear & Bending Moment"
    c_sch.x_axis.title = "Station y (m)"
    c_sch.y_axis.title = "Load (N / N*m)"
    data_sch = Reference(ws, min_col=3, max_col=4, min_row=3, max_row=s_end)
    cats_sch = Reference(ws, min_col=1, min_row=s_start, max_row=s_end)
    c_sch.add_data(data_sch, titles_from_data=True)
    c_sch.set_categories(cats_sch)
    c_sch.width = 15
    c_sch.height = 10
    ws.add_chart(c_sch, f"A{chart_row}")

    # Chart 2: V-n ScatterChart
    c_vn = ScatterChart()
    c_vn.title = "ASTM F3116-24 V-n Envelope"
    c_vn.x_axis.title = "V_EAS (m/s)"
    c_vn.y_axis.title = "Load Factor n (G)"
    x_ref = Reference(ws, min_col=7, min_row=v_start, max_row=v_end)
    for col_idx in (8, 9, 10, 11):
        y_ref = Reference(ws, min_col=col_idx, min_row=3, max_row=v_end)
        series = Series(y_ref, x_ref, title_from_data=True)
        c_vn.series.append(series)
    c_vn.width = 15
    c_vn.height = 10
    ws.add_chart(c_vn, f"G{chart_row}")

    _auto_fit_columns(ws)


def _populate_mc_redteam_sheet(
    wb: Workbook,
    spec: AircraftSpec,
    mc: MonteCarloSummary,
    mode: FidelityLevel | None,
) -> None:
    ws = wb.create_sheet("04_MonteCarlo_RedTeam")
    ws["A1"] = f"Monte Carlo Uncertainty (N={mc.n_samples}, seed={mc.seed}) & Red-Team S0-S6b"
    ws["A1"].font = _TITLE_FONT

    ws["A2"] = "Redline Pass Rate"
    ws["B2"] = float(mc.redline_pass_rate)
    ws["C2"] = "P95 Redline Gate"
    ws["D2"] = "PASS" if mc.p95_redline_passed else "FAIL"
    ws["E2"] = "Voltage Collapse Rate"
    ws["F2"] = float(mc.voltage_collapse_rate)

    kpi_headers = ["KPI", "P5", "P50", "P95", "Mean", "Std", "Min", "Max", "P95-P5 Spread"]
    for c_idx, h in enumerate(kpi_headers, start=1):
        ws.cell(row=4, column=c_idx, value=h)
    _style_header_row(ws, 4, len(kpi_headers))

    k_start = 5
    kpi_items = list(mc.kpis.items())
    for i, (kpi_name, st) in enumerate(kpi_items):
        r = k_start + i
        ws.cell(row=r, column=1, value=kpi_name)
        ws.cell(row=r, column=2, value=float(st.p5) if math.isfinite(st.p5) else 0.0)
        ws.cell(row=r, column=3, value=float(st.p50) if math.isfinite(st.p50) else 0.0)
        ws.cell(row=r, column=4, value=float(st.p95) if math.isfinite(st.p95) else 0.0)
        ws.cell(row=r, column=5, value=float(st.mean) if math.isfinite(st.mean) else 0.0)
        ws.cell(row=r, column=6, value=float(st.std) if math.isfinite(st.std) else 0.0)
        ws.cell(row=r, column=7, value=float(st.min_val) if math.isfinite(st.min_val) else 0.0)
        ws.cell(row=r, column=8, value=float(st.max_val) if math.isfinite(st.max_val) else 0.0)
        ws.cell(row=r, column=9, value=f"=D{r}-B{r}")
    k_end = k_start + len(kpi_items) - 1

    # Redline pass rates table below KPI table
    pr_hdr_r = k_end + 3
    ws.cell(row=pr_hdr_r, column=1, value="Redline Symbol")
    ws.cell(row=pr_hdr_r, column=2, value="MC Pass Rate")
    _style_header_row(ws, pr_hdr_r, 2)
    pr_start = pr_hdr_r + 1
    for i, (sym, rate) in enumerate(mc.redline_pass_rates.items()):
        r = pr_start + i
        ws.cell(row=r, column=1, value=sym)
        ws.cell(row=r, column=2, value=float(rate))
    pr_end = pr_start + len(mc.redline_pass_rates) - 1
    if mc.redline_pass_rates:
        ws.cell(row=pr_end + 1, column=1, value="MIN PASS RATE").font = _BOLD_FONT
        ws.cell(row=pr_end + 1, column=2, value=f"=MIN(B{pr_start}:B{pr_end})")
        ws.cell(row=pr_end + 2, column=1, value="AVG PASS RATE").font = _BOLD_FONT
        ws.cell(row=pr_end + 2, column=2, value=f"=AVERAGE(B{pr_start}:B{pr_end})")

        chart = BarChart()
        chart.type = "col"
        chart.title = "Monte Carlo Hard Redline Pass Rates"
        chart.y_axis.title = "Pass Rate (0-1)"
        data_ref = Reference(ws, min_col=2, min_row=pr_hdr_r, max_row=pr_end)
        cats_ref = Reference(ws, min_col=1, min_row=pr_start, max_row=pr_end)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.width = 16
        chart.height = 10
        ws.add_chart(chart, "M4")

    # Red-Team S0..S6b table
    rt_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
    rt = run_redteam_scenarios(spec, mode=rt_mode)
    rt_hdr_r = pr_hdr_r
    rt_headers = ["Scenario", "Temp (C)", "V_cr (m/s)", "W_act (kg)", "V_s (m/s)", "t_real (min)", "SF_spar", "Passed"]
    for off, h in enumerate(rt_headers):
        ws.cell(row=rt_hdr_r, column=4 + off, value=h)
        cell = ws.cell(row=rt_hdr_r, column=4 + off)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    rt_start = rt_hdr_r + 1
    for i, sc in enumerate(rt.scenarios):
        r = rt_start + i
        ws.cell(row=r, column=4, value=sc.scenario_id)
        ws.cell(row=r, column=5, value=float(sc.temperature_c))
        ws.cell(row=r, column=6, value=float(sc.v_cruise_ms))
        ws.cell(row=r, column=7, value=float(sc.w_act_kg))
        ws.cell(row=r, column=8, value=float(sc.v_stall_ms) if math.isfinite(sc.v_stall_ms) else 0.0)
        ws.cell(row=r, column=9, value=float(sc.t_real_min) if math.isfinite(sc.t_real_min) else 0.0)
        ws.cell(row=r, column=10, value=float(sc.sf_spar) if math.isfinite(sc.sf_spar) else 0.0)
        ws.cell(row=r, column=11, value="PASS" if sc.hard_passed else "FAIL")
    rt_end = rt_start + len(rt.scenarios) - 1
    ws.cell(row=rt_end + 1, column=4, value="WORST CASE").font = _BOLD_FONT
    ws.cell(row=rt_end + 1, column=8, value=f"=MAX(H{rt_start}:H{rt_end})")
    ws.cell(row=rt_end + 1, column=9, value=f"=MIN(I{rt_start}:I{rt_end})")
    ws.cell(row=rt_end + 1, column=10, value=f"=MIN(J{rt_start}:J{rt_end})")
    ws.cell(row=rt_end + 1, column=11, value=f'=COUNTIF(K{rt_start}:K{rt_end},"PASS")')

    _auto_fit_columns(ws)


def _populate_gate3_exchange_sheet(
    wb: Workbook,
    entries: Sequence[Gate3LogEntry],
) -> None:
    ws = wb.create_sheet("Gate3_Exchange")
    for c_idx, col_name in enumerate(GATE3_EXCHANGE_COLUMNS, start=1):
        ws.cell(row=1, column=c_idx, value=col_name)
    _style_header_row(ws, 1, len(GATE3_EXCHANGE_COLUMNS))

    # Write exact floats for predicted/measured and live Excel formula for k_cal (col L = H/G).
    for row_offset, entry in enumerate(entries, start=2):
        values = (
            entry.entry_id,
            entry.id,
            entry.timestamp_utc,
            entry.config_id,
            entry.subsystem,
            entry.kpi,
            float(entry.predicted),
            float(entry.measured),
            entry.unit,
            entry.tolerance_spec,
            entry.status,
            f"=IF(G{row_offset}=0,1,H{row_offset}/G{row_offset})",
            entry.operator,
            entry.notes,
        )
        for c_idx, val in enumerate(values, start=1):
            ws.cell(row=row_offset, column=c_idx, value=val)

    _auto_fit_columns(ws, max_width=45)


def export_xlsx(
    spec: AircraftSpec,
    out_path: str | Path,
    *,
    bundle: SolveBundle | None = None,
    matrix: ComparisonMatrix | None = None,
    mc_summary: MonteCarloSummary | None = None,
    gate3_entries: Sequence[Gate3LogEntry] | None = None,
    mode: FidelityLevel | None = None,
    caliber: Literal["limit", "bom"] = "limit",
) -> Path:
    """Export multi-sheet audit workbook (.xlsx) with live formulas, charts, and Gate3_Exchange."""
    dest = Path(out_path)
    if dest.suffix.lower() != ".xlsx":
        raise PhysicsValidationError(f"export_xlsx target must have .xlsx suffix, got '{dest}'")

    solved = bundle or solve_single(spec, mode=mode, caliber=caliber)
    mat_mode: FidelityLevel | None = mode or "L1"
    mat = matrix or compare_configs([spec], mode=mat_mode, caliber=caliber)
    mc_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
    mc = mc_summary
    if mc is None:
        mc_res = run_monte_carlo(spec, n_samples=500, seed=42, mode=mc_mode, caliber=caliber)
        assert isinstance(mc_res, MonteCarloSummary)
        mc = mc_res

    entries = list(gate3_entries) if gate3_entries is not None else _build_default_gate3_entries(spec, solved)

    wb = Workbook()
    _populate_kpi_sheet(wb, spec, solved)
    _populate_matrix_sheet(wb, mat)
    _populate_schrenk_vn_sheet(wb, solved)
    _populate_mc_redteam_sheet(wb, spec, mc, mode)
    _populate_gate3_exchange_sheet(wb, entries)

    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return dest
