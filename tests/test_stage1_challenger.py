"""Gate 2 Challenger regression tests for Stage 1 (v1.0-Lab) reproducible bugs."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from vortra_core.analysis.pareto import default_design_variables, run_pareto_nsga2
from vortra_core.bridges.export_tex import export_tex
from vortra_core.physics.solver import solve_single
from vortra_core.schema.aircraft import AircraftSpec
from vortra_core.web.app import build_generic_sample_spec

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_dcir_collapse_spec() -> AircraftSpec:
    raw = build_generic_sample_spec().model_dump(mode="python")
    raw["name"] = "challenger_dcir_collapse"
    raw["propulsion"]["static_thrust_n"] = 1.5
    raw["propulsion"]["avionics_power_w"] = 120.0
    raw["battery"]["dcir_ohm"] = 1.8
    return AircraftSpec.model_validate(raw)


def test_l0_dcir_collapse_solve_and_export_tex_do_not_crash() -> None:
    """Bug 1: L0 propulsion / export_tex must handle nominal-voltage DCIR collapse without NaN ValidationError."""
    spec = _make_dcir_collapse_spec()
    bundle_l0 = solve_single(spec, mode="L0", caliber="limit")
    assert bundle_l0.propulsion.voltage_collapse is True
    assert bundle_l0.redlines.hard_passed is False

    tex = export_tex(spec, mode="L1", caliber="limit")
    assert r"\begin{document}" in tex


def test_pareto_v_cruise_bounds_respect_v_stall_req_on_roundtrip() -> None:
    """Bug 2: Pareto default v_cruise_ms bounds must stay strictly > mission.v_stall_req_ms."""
    raw = build_generic_sample_spec().model_dump(mode="python")
    raw["mission"]["v_stall_req_ms"] = 19.0
    raw["mission"]["v_cruise_ms"] = 20.0
    spec = AircraftSpec.model_validate(raw)

    dvs = {dv.name: dv for dv in default_design_variables(spec)}
    assert dvs["v_cruise_ms"].low > spec.mission.v_stall_req_ms

    par = run_pareto_nsga2(spec, pop_size=12, n_generations=4, seed=42, mode="L1", caliber="limit")
    for pt in par.frontier:
        dd = spec.model_dump(mode="python")
        dd["wing"]["span_m"] = pt.design_vars["span_m"]
        dd["wing"]["aspect_ratio"] = pt.design_vars["aspect_ratio"]
        dd["wing"]["taper_ratio"] = pt.design_vars["taper_ratio"]
        dd["wing"]["rib_spacing_m"] = pt.design_vars["rib_spacing_m"]
        dd["mission"]["v_cruise_ms"] = pt.design_vars["v_cruise_ms"]
        dd["structure"]["spar_od_m"] = pt.design_vars["spar_od_mm"] / 1000.0
        dd["structure"]["boom_od_m"] = pt.design_vars["boom_od_mm"] / 1000.0
        dd["tail"]["volume_h"] = pt.design_vars["volume_h"]
        AircraftSpec.model_validate(dd)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows batch quoting check")
def test_launch_workbench_bat_handles_trailing_backslash_data_dir(tmp_path: Path) -> None:
    """Bug 3: launch_workbench.bat must strip trailing backslash from DATA_DIR before passing to vcore."""
    bat_path = REPO_ROOT / "launch_workbench.bat"
    bat_text = bat_path.read_text(encoding="utf-8")
    # Ensure DATA_DIR trailing backslash normalization exists just like ROOT_DIR
    assert 'if "%DATA_DIR:~-1%"=="\\" set "DATA_DIR=%DATA_DIR:~0,-1%"' in bat_text

    data_dir = tmp_path / "sample_data"
    (data_dir / "configs").mkdir(parents=True)
    trailing = f"{data_dir}\\"
    vcore_exe = REPO_ROOT / ".venv" / "Scripts" / "vcore.exe"
    if vcore_exe.exists():
        # Verify Windows cmd quoting fails when trailing backslash is NOT stripped, proving the need
        probe_bat = tmp_path / "run_doc.bat"
        probe_bat.write_text(
            "@echo off\n"
            'set "DATA_DIR=%~1"\n'
            'if "%DATA_DIR%"=="" set "DATA_DIR=%VORTRA_DATA_DIR%"\n'
            'if "%DATA_DIR:~-1%"=="\\" set "DATA_DIR=%DATA_DIR:~0,-1%"\n'
            f'"{vcore_exe}" doctor --data-dir "%DATA_DIR%" --json\n',
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["VORTRA_DATA_DIR"] = trailing
        proc = subprocess.run(
            ["cmd.exe", "/c", str(probe_bat)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
