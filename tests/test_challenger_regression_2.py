"""Gate 2 Challenger Shard 2 regression and empirical probe tests.

Covers:
1. Vectorized MC stress (N=5,000 & N=10,000), PCG64 determinism, and solve_batch vs solve_single
   < 1e-12 parity across varied geometry & BOM configurations.
2. Pareto INFEASIBLE frontier & read-only advise under conflicting redlines.
3. Multi-config .xlsx chart layout (>= 3 configs), formula hygiene, and Gate3_Exchange
   measured-cell edit -> import_gate3 k_cal recomputation round-trip.
4. Offline web workbench API error handling (malformed JSON, partial/NaN payloads, list bodies,
   bad integer params -> explicit 4xx, never 500).
"""

from __future__ import annotations

import copy
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import openpyxl
import pytest
import uvicorn

from vortra_core.analysis.advise import advise
from vortra_core.analysis.matrix import compare_configs
from vortra_core.analysis.montecarlo import run_monte_carlo
from vortra_core.analysis.pareto import run_pareto_nsga2
from vortra_core.bridges.export_xlsx import export_xlsx
from vortra_core.bridges.import_gate3 import import_gate3
from vortra_core.calibration.store import CalibrationStore
from vortra_core.physics.solver import solve_batch, solve_single
from vortra_core.schema.aircraft import AircraftSpec, BomItem
from vortra_core.web.app import create_app

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def _make_full_bom_synthetic_spec() -> AircraftSpec:
    """Synthetic spec whose BOM includes wing, spar, boom, and payload formula items."""
    base = AircraftSpec.from_yaml(FIXTURE_YAML)
    base.wing.wing_mass_override_kg = None
    base.bom_items = [
        BomItem(
            item_id="B01",
            category="airframe",
            name="fuselage_shell",
            est_mass_kg=0.85,
            measured_mass_kg=0.85,
            x_arm_m=0.38,
            formula_rule="fixed",
            provenance="measured",
        ),
        BomItem(
            item_id="B02",
            category="wing",
            name="main_wing",
            est_mass_kg=0.55,
            measured_mass_kg=None,
            x_arm_m=0.40,
            formula_rule="wing",
            provenance="assumed",
        ),
        BomItem(
            item_id="B03",
            category="structure",
            name="main_spar",
            est_mass_kg=0.20,
            measured_mass_kg=None,
            x_arm_m=0.40,
            formula_rule="spar",
            provenance="assumed",
        ),
        BomItem(
            item_id="B04",
            category="structure",
            name="tail_boom",
            est_mass_kg=0.12,
            measured_mass_kg=None,
            x_arm_m=0.98,
            formula_rule="boom",
            provenance="assumed",
        ),
        BomItem(
            item_id="B05",
            category="battery",
            name="pack_4s2p",
            est_mass_kg=0.65,
            measured_mass_kg=0.65,
            x_arm_m=0.34,
            formula_rule="batt",
            provenance="measured",
        ),
        BomItem(
            item_id="B06",
            category="payload",
            name="sensor_pod",
            est_mass_kg=1.50,
            measured_mass_kg=1.50,
            x_arm_m=0.44,
            formula_rule="payload",
            provenance="measured",
        ),
    ]
    return base


def test_mc_stress_10000_and_pcg64_determinism() -> None:
    """N=5,000 (< 3s) and N=10,000 stress check remain deterministic under PCG64(seed)."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    s5_a, smp5_a = run_monte_carlo(spec, n_samples=5000, seed=2026, mode="L1", return_samples=True)
    s5_b, smp5_b = run_monte_carlo(spec, n_samples=5000, seed=2026, mode="L1", return_samples=True)
    assert s5_a.elapsed_s < 3.0
    assert all(np.array_equal(smp5_a[k], smp5_b[k], equal_nan=True) for k in smp5_a)

    s10, smp10 = run_monte_carlo(spec, n_samples=10000, seed=2026, mode="L1", return_samples=True)
    assert s10.n_samples == 10000
    assert s10.elapsed_s < 6.0
    assert len(smp10["t_real_min"]) == 10000


@pytest.mark.parametrize("caliber", ["limit", "bom"])
@pytest.mark.parametrize(
    ("override_dict", "mut_fn"),
    [
        ({"span_m": 2.25}, lambda s: setattr(s.wing, "span_m", 2.25)),
        ({"aspect_ratio": 7.2}, lambda s: setattr(s.wing, "aspect_ratio", 7.2)),
        ({"taper_ratio": 1.0}, lambda s: setattr(s.wing, "taper_ratio", 1.0)),
        ({"spar_od_m": 0.036}, lambda s: setattr(s.structure, "spar_od_m", 0.036)),
        ({"boom_od_m": 0.032}, lambda s: setattr(s.structure, "boom_od_m", 0.032)),
        ({"rib_spacing_m": 0.09}, lambda s: setattr(s.wing, "rib_spacing_m", 0.09)),
    ],
)
def test_regression_solve_batch_parity_with_dynamic_cg_and_geometry(
    caliber: str,
    override_dict: dict[str, float],
    mut_fn: object,
) -> None:
    """Regression: solve_batch must match solve_single (< 1e-12) when geometry/mass/CG changes."""
    spec = _make_full_bom_synthetic_spec()
    arr_ovr = {k: np.array([v, v], dtype=np.float64) for k, v in override_dict.items()}
    bres = solve_batch(spec, overrides=arr_ovr, mode="L1", caliber=caliber)  # type: ignore[arg-type]

    sc_spec = copy.deepcopy(spec)
    mut_fn(sc_spec)  # type: ignore[operator]
    sres = solve_single(sc_spec, mode="L1", caliber=caliber)  # type: ignore[arg-type]

    checks = [
        ("oew_kg", float(bres["oew_kg"][0]), sres.mass.oew_kg),
        ("w_act_kg", float(bres["w_act_kg"][0]), sres.mass.w_act_kg),
        ("v_stall_ms", float(bres["v_stall_ms"][0]), sres.aerodynamics.v_stall_ms),
        ("cl_max_eff", float(bres["cl_max_eff"][0]), sres.aerodynamics.cl_max_eff),
        ("sm_c1", float(bres["sm_c1"][0]), sres.stability.sm_c1),
        ("sm_c3", float(bres["sm_c3"][0]), sres.stability.sm_c3),
        ("t_real_min", float(bres["t_real_min"][0]), sres.propulsion.t_real_min),
        ("sf_spar", float(bres["sf_spar"][0]), sres.structures.sf_spar),
        ("sf_boom", float(bres["sf_boom"][0]), sres.structures.sf_boom),
    ]
    for name, v_batch, v_single in checks:
        assert abs(v_batch - v_single) < 1e-12, (
            f"{name} parity mismatch ({caliber}, {override_dict}): "
            f"batch={v_batch:.12g} vs single={v_single:.12g}"
        )


def test_regression_solve_batch_parity_generic_bom_without_spar_or_boom() -> None:
    """Regression: solve_batch oew_kg must match solve_single when bom_items omits spar/boom."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    for key, val, mut_fn in [
        ("span_m", 2.3, lambda s: setattr(s.wing, "span_m", 2.3)),
        ("spar_od_m", 0.036, lambda s: setattr(s.structure, "spar_od_m", 0.036)),
        ("boom_od_m", 0.032, lambda s: setattr(s.structure, "boom_od_m", 0.032)),
    ]:
        bres = solve_batch(spec, overrides={key: np.array([val, val])}, mode="L1", caliber="limit")
        sc_spec = copy.deepcopy(spec)
        mut_fn(sc_spec)
        sres = solve_single(sc_spec, mode="L1", caliber="limit")
        assert abs(float(bres["oew_kg"][0]) - sres.mass.oew_kg) < 1e-12, (
            f"oew_kg mismatch for {key}={val}: batch={bres['oew_kg'][0]} vs single={sres.mass.oew_kg}"
        )


def test_pareto_infeasible_frontier_and_readonly_advise() -> None:
    """Conflicting redlines return INFEASIBLE sorted Minimum-Violation Frontier; advise stays read-only."""
    raw_before = FIXTURE_YAML.read_text(encoding="utf-8")
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    inf_spec = copy.deepcopy(spec)
    inf_spec.mission.oew_max_kg = 1.0
    inf_spec.mission.v_stall_req_ms = 5.0

    pareto = run_pareto_nsga2(inf_spec, pop_size=20, n_generations=8, seed=42, mode="L1")
    assert pareto.status == "INFEASIBLE"
    assert pareto.feasible_count == 0
    assert pareto.bottleneck_constraint is not None
    cvs = [c.total_violation for c in pareto.frontier]
    assert len(cvs) >= 1
    assert cvs == sorted(cvs)

    bundle = solve_single(inf_spec, mode="L1", caliber="limit")
    report = advise(inf_spec, bundle)
    assert report.overall_status == "FAIL"
    assert any(it.kpi_symbol == "OEW" for it in report.items)
    assert any(it.kpi_symbol == "V_s" for it in report.items)
    assert FIXTURE_YAML.read_text(encoding="utf-8") == raw_before


def test_regression_xlsx_multiconfig_chart_no_overlap(tmp_path: Path) -> None:
    """Regression: 02_MultiConfig_Matrix chart must not overlap MIN/MAX rows when >= 3 configs."""
    base = AircraftSpec.from_yaml(FIXTURE_YAML)
    cfg_a = base.model_copy(deep=True)
    cfg_a.name = "cfg_a"
    cfg_b = base.model_copy(deep=True)
    cfg_b.name = "cfg_b"
    cfg_b.wing.aspect_ratio = 7.0
    cfg_c = base.model_copy(deep=True)
    cfg_c.name = "cfg_c"
    cfg_c.wing.span_m = 2.1
    cfg_d = base.model_copy(deep=True)
    cfg_d.name = "cfg_d"
    cfg_d.mission.v_cruise_ms = 20.0

    mat = compare_configs([cfg_a, cfg_b, cfg_c, cfg_d], mode="L1", caliber="limit")
    xlsx_path = tmp_path / "multi_4.xlsx"
    export_xlsx(cfg_a, xlsx_path, matrix=mat, mode="L1", caliber="limit")

    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    ws = wb["02_MultiConfig_Matrix"]
    assert ws.max_row == 10  # header(3) + 4 configs(4..7) + AVG(8), MIN(9), MAX(10)

    charts = getattr(ws, "_charts", [])
    assert len(charts) >= 1
    for ch in charts:
        anchor_row = ch.anchor._from.row + 1  # 1-based Excel row
        anchor_col = ch.anchor._from.col + 1  # 1-based Excel col
        assert anchor_row > ws.max_row or anchor_col > ws.max_column, (
            f"Chart anchored at row={anchor_row}, col={anchor_col} overlaps table "
            f"(1..{ws.max_row}, 1..{ws.max_column})"
        )


def test_regression_gate3_exchange_edit_measured_recomputes_kcal(tmp_path: Path) -> None:
    """Regression: editing 'measured' in Gate3_Exchange recomputes k_cal and appends cleanly."""
    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    store = CalibrationStore(tmp_path / "gate3_logs.jsonl")
    e0, _ = store.record(
        id="G3-01",
        config_id=spec.name,
        predicted=12.0,
        measured=12.0,
        unit="m/s",
        tolerance_spec="<=12.0",
        status="GREEN",
        subsystem="aerodynamics",
        kpi="v_stall_ms",
        operator="qa_engineer",
    )

    xlsx_path = tmp_path / "gate3_edit.xlsx"
    export_xlsx(spec, xlsx_path, gate3_entries=[e0], mode="L1", caliber="limit")

    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb["Gate3_Exchange"]
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    meas_col = headers.index("measured") + 1
    ws.cell(row=2, column=meas_col).value = 13.5
    wb.save(xlsx_path)
    wb.close()

    imported = import_gate3(xlsx_path, store=store)
    assert len(imported) == 1
    assert imported[0].measured == pytest.approx(13.5)
    assert imported[0].k_cal == pytest.approx(13.5 / 12.0, rel=1e-12)

    all_entries = store.list_entries()
    assert len(all_entries) == 2
    assert all_entries[0].entry_id == e0.entry_id
    assert all_entries[0].measured == pytest.approx(12.0)
    assert all_entries[1].measured == pytest.approx(13.5)
    assert all_entries[1].k_cal == pytest.approx(13.5 / 12.0, rel=1e-12)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_regression_web_api_malformed_and_nan_inputs_return_4xx_not_500(tmp_path: Path) -> None:
    """Regression: malformed JSON, non-dict JSON, partial/NaN spec, and bad ints return 4xx, never 500."""
    port = _free_port()
    app = create_app(data_dir=tmp_path)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/api/health", timeout=1.0):
                break
        except Exception:
            time.sleep(0.05)

    def _post_raw(path: str, payload: bytes) -> tuple[int, str]:
        req = urllib.request.Request(
            f"{base}{path}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace")

    try:
        for ep in (
            "/api/solve",
            "/api/matrix",
            "/api/montecarlo",
            "/api/sensitivity",
            "/api/advise",
            "/api/pareto",
            "/api/export/xlsx",
        ):
            for label, raw in [
                ("malformed_json", b"{bad json"),
                ("list_body", b"[1, 2, 3]"),
                ("partial_nan_spec", b'{"spec": {"wing": {"span_m": NaN}}}'),
            ]:
                code, body = _post_raw(ep, raw)
                assert 400 <= code < 500, f"POST {ep} ({label}) returned {code}: {body[:200]}"
                parsed = json.loads(body)
                assert "error" in parsed or "detail" in parsed

        for ep, bad_payload in [
            ("/api/montecarlo", b'{"n_samples": "not_an_int"}'),
            ("/api/montecarlo", b'{"n_samples": NaN}'),
            ("/api/pareto", b'{"pop_size": "bad"}'),
            ("/api/pareto", b'{"n_generations": NaN}'),
        ]:
            code, body = _post_raw(ep, bad_payload)
            assert 400 <= code < 500, f"POST {ep} ({bad_payload!r}) returned {code}: {body[:200]}"
    finally:
        server.should_exit = True
        th.join(timeout=5.0)
