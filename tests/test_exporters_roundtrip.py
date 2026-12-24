"""Gate C black-box tests: all 5 exporters, zero .xlsx formula errors, and lossless import-gate3."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
EXCEL_ERROR_TOKENS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!")


def _check_formula_syntax(formula: str) -> None:
    """Offline structural syntax check for Excel formulas (zero GUI required)."""
    assert formula.startswith("=") and len(formula) > 1
    body = formula[1:]
    for err in EXCEL_ERROR_TOKENS:
        assert err not in body.upper(), f"Formula contains error token {err}: {formula}"
    depth = 0
    in_quotes = False
    for ch in body:
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                assert depth >= 0, f"Unbalanced closing parenthesis in formula: {formula}"
    assert not in_quotes, f"Unterminated string literal in formula: {formula}"
    assert depth == 0, f"Unbalanced parentheses in formula: {formula}"


def test_all_5_exporters_and_xlsx_formula_audit(tmp_path: Path) -> None:
    """Generate all 5 export formats, verify zero Excel formula errors, and check content."""
    from vortra_core.analysis.matrix import compare_configs, compute_tw_ws_constraints
    from vortra_core.analysis.montecarlo import run_monte_carlo
    from vortra_core.analysis.pareto import run_pareto_nsga2
    from vortra_core.analysis.sensitivity import run_tornado_sensitivity
    from vortra_core.bridges.export_html import export_html
    from vortra_core.bridges.export_param import export_param
    from vortra_core.bridges.export_tex import export_tex
    from vortra_core.bridges.export_vspscript import export_vspscript
    from vortra_core.bridges.export_xlsx import export_xlsx
    from vortra_core.calibration.store import CalibrationStore
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    bundle = solve_single(spec, mode="L1", caliber="limit")
    matrix = compare_configs([spec], mode="L1", caliber="limit")
    constraints = compute_tw_ws_constraints(spec, n_points=30)
    mc_summary, mc_samples = run_monte_carlo(
        spec, n_samples=200, seed=42, mode="L1", caliber="limit", return_samples=True
    )
    tornado = run_tornado_sensitivity(spec, mode="L1", caliber="limit")
    pareto = run_pareto_nsga2(spec, pop_size=16, n_generations=5, seed=42)

    store = CalibrationStore(tmp_path / "gate3_logs.jsonl")
    entry, _ = store.record(
        id="G3-01",
        config_id=spec.name,
        predicted=bundle.aerodynamics.v_stall_ms,
        measured=bundle.aerodynamics.v_stall_ms * 0.99,
        unit="m/s",
        tolerance_spec="<=12.0",
        status="GREEN",
        subsystem="aerodynamics",
        kpi="v_stall_ms",
        operator="qa_tester",
        notes="baseline check",
    )

    # 1. Audit .xlsx
    xlsx_path = tmp_path / "audit.xlsx"
    export_xlsx(
        spec,
        xlsx_path,
        bundle=bundle,
        matrix=matrix,
        mc_summary=mc_summary,
        gate3_entries=[entry],
        mode="L1",
        caliber="limit",
    )
    assert xlsx_path.exists() and xlsx_path.stat().st_size > 1000

    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    for expected_sheet in (
        "01_KPI_Summary",
        "02_MultiConfig_Matrix",
        "03_Schrenk_Vn",
        "04_MonteCarlo_RedTeam",
        "Gate3_Exchange",
    ):
        assert expected_sheet in wb.sheetnames

    formula_count = 0
    total_charts = 0
    for name in wb.sheetnames:
        ws = wb[name]
        total_charts += len(getattr(ws, "_charts", []))
        for row in ws.iter_rows(values_only=True):
            for cell_val in row:
                if isinstance(cell_val, str):
                    for err in EXCEL_ERROR_TOKENS:
                        assert err not in cell_val, f"Excel error {err} in {name}: {cell_val}"
                    if cell_val.startswith("="):
                        _check_formula_syntax(cell_val)
                        formula_count += 1
    assert formula_count >= 20, f"Expected live formulas in audit.xlsx, got {formula_count}"
    assert total_charts >= 1, "Expected embedded openpyxl chart(s) in audit.xlsx"

    # 2. Standalone Offline HTML
    html_path = tmp_path / "report.html"
    html_text = export_html(
        spec,
        html_path,
        bundle=bundle,
        matrix=matrix,
        constraint_diagram=constraints,
        mc_summary=mc_summary,
        mc_samples=mc_samples,
        tornado=tornado,
        pareto=pareto,
    )
    assert html_path.exists()
    assert not re.search(r"https?://|cdn\.|fonts\.googleapis", html_text, flags=re.IGNORECASE)
    for canvas_id in ("vnChart", "twWsChart", "schrenkChart", "tornadoChart", "paretoChart", "mcChart"):
        assert canvas_id in html_text

    # 3. LaTeX .tex
    tex_path = tmp_path / "manual.tex"
    tex_text = export_tex(spec, tex_path, bundle=bundle, matrix=matrix, mc_summary=mc_summary)
    assert tex_path.exists()
    assert r"\begin{document}" in tex_text and r"\end{document}" in tex_text
    assert "Nita" in tex_text or "Scholz" in tex_text or "ASTM" in tex_text

    # 4. ArduPlane .param
    param_path = tmp_path / "ardupilot.param"
    param_text = export_param(spec, param_path, bundle=bundle)
    assert param_path.exists()
    for pkey in (
        "ARSPD_FBW_MIN",
        "TRIM_ARSPD_CM",
        "ARSPD_FBW_MAX",
        "STALL_PREVENTION",
        "TECS_PITCH_MIN",
        "BATT_CAPACITY",
        "BATT_CRT_VOLT",
    ):
        assert pkey in param_text

    # 5. OpenVSP .vspscript
    vsp_path = tmp_path / "aircraft.vspscript"
    vsp_text = export_vspscript(spec, vsp_path, bundle=bundle)
    assert vsp_path.exists()
    assert "WING" in vsp_text.upper() and "FUSELAGE" in vsp_text.upper()


def test_import_gate3_lossless_roundtrip_and_cli(tmp_path: Path) -> None:
    """Export Gate3_Exchange -> edit measured cell -> import-gate3 round-trips losslessly."""
    from vortra_core.bridges.export_xlsx import export_xlsx
    from vortra_core.bridges.import_gate3 import import_gate3
    from vortra_core.calibration.store import CalibrationStore
    from vortra_core.physics.solver import solve_single
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    bundle = solve_single(spec, mode="L1", caliber="limit")

    store = CalibrationStore(tmp_path / "gate3_logs.jsonl")
    e1, _ = store.record(
        id="G3-01",
        config_id=spec.name,
        predicted=bundle.aerodynamics.v_stall_ms,
        measured=10.85,
        unit="m/s",
        tolerance_spec="<=12.0",
        status="GREEN",
        subsystem="aerodynamics",
        kpi="v_stall_ms",
        operator="tester_a",
        notes="wind tunnel run 1",
    )

    xlsx_path = tmp_path / "gate3_roundtrip.xlsx"
    export_xlsx(spec, xlsx_path, bundle=bundle, gate3_entries=[e1])

    # Round-trip directly into a fresh store
    fresh_store = CalibrationStore(tmp_path / "fresh_gate3.jsonl")
    imported = import_gate3(xlsx_path, store=fresh_store)
    assert len(imported) >= 1
    match = next(x for x in imported if x.id == "G3-01")
    assert match.entry_id == e1.entry_id
    assert match.config_id == e1.config_id
    assert match.predicted == pytest.approx(e1.predicted, rel=1e-9)
    assert match.measured == pytest.approx(e1.measured, rel=1e-9)
    assert match.k_cal == pytest.approx(e1.k_cal, rel=1e-9)
    assert match.status == e1.status
    assert match.operator == e1.operator
    assert match.notes == e1.notes

    # Edit measured cell in Gate3_Exchange and verify import_gate3 recomputes k_cal = measured / predicted
    wb_edit = openpyxl.load_workbook(xlsx_path)
    ws_g3 = wb_edit["Gate3_Exchange"]
    headers = [ws_g3.cell(row=1, column=c).value for c in range(1, ws_g3.max_column + 1)]
    meas_col = headers.index("measured") + 1
    new_measured = 11.42
    ws_g3.cell(row=2, column=meas_col, value=new_measured)
    wb_edit.save(xlsx_path)
    wb_edit.close()

    reimported = import_gate3(xlsx_path, store=fresh_store)
    updated_match = next(x for x in reimported if x.id == "G3-01")
    assert updated_match.measured == pytest.approx(new_measured, rel=1e-9)
    assert updated_match.k_cal == pytest.approx(new_measured / e1.predicted, rel=1e-9)
    stored_entries = fresh_store.list_entries()
    assert len(stored_entries) == 2
    assert stored_entries[0].entry_id == e1.entry_id
    assert stored_entries[0].measured == pytest.approx(e1.measured, rel=1e-9)
    assert stored_entries[1].measured == pytest.approx(new_measured, rel=1e-9)
    assert stored_entries[1].k_cal == pytest.approx(new_measured / e1.predicted, rel=1e-9)

    # CLI `vcore export --format all` & `vcore import-gate3`
    cli_out = tmp_path / "cli_exports"
    proc_exp = subprocess.run(
        [
            sys.executable,
            "-m",
            "vortra_core.cli",
            "export",
            str(FIXTURE_YAML),
            "--format",
            "all",
            "--out",
            str(cli_out),
            "--mc-samples",
            "50",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_exp.returncode == 0, proc_exp.stderr
    assert len(list(cli_out.glob("*"))) >= 5

    cli_xlsx = next(cli_out.glob("*.xlsx"))
    proc_imp = subprocess.run(
        [
            sys.executable,
            "-m",
            "vortra_core.cli",
            "import-gate3",
            str(cli_xlsx),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_imp.returncode == 0, proc_imp.stderr
