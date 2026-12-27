"""Tests for v1.2 Schema SSOT (`schema_version`, `extensions`, and `auto-sized` provenance)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from vortra_core import __version__
from vortra_core.bridges.export_html import export_html
from vortra_core.bridges.export_xlsx import export_xlsx
from vortra_core.exceptions import PhysicsValidationError
from vortra_core.physics import solver
from vortra_core.schema.aircraft import AircraftSpec, WingSpec

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"


def _flatten_numeric_kpis(bundle: Any) -> dict[str, float]:
    flat: dict[str, float] = {}
    for section in (
        "atmosphere",
        "geometry",
        "mass",
        "aerodynamics",
        "stability",
        "propulsion",
        "loads",
        "structures",
    ):
        obj = getattr(bundle, section, None)
        if obj is None:
            continue
        data = obj.model_dump() if hasattr(obj, "model_dump") else dict(obj)
        for k, v in data.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                flat[k] = float(v)
    return flat


def test_tsch01_legacy_v11_backfill_default_v12_and_l0_baseline(tmp_path: Path) -> None:
    """T-SCH-01: Legacy YAML backfills schema_version='1.1', Python ctor defaults to '1.2', L0 intact."""
    assert __version__ == "1.2.0"

    # Python constructor defaults to schema_version="1.2" and extensions={}
    ctor_spec = AircraftSpec(wing=WingSpec(span_m=1.8, aspect_ratio=6.0))
    assert ctor_spec.schema_version == "1.2"
    assert ctor_spec.extensions == {}

    # Legacy v1.1 YAML without schema_version loads as "1.1" and extensions={}
    legacy_spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    assert legacy_spec.schema_version == "1.1"
    assert legacy_spec.extensions == {}

    # Explicit v1.2 spec solves identically to legacy v1.1 spec in L0 mode
    raw_v12 = yaml.safe_load(FIXTURE_YAML.read_text(encoding="utf-8"))
    raw_v12["schema_version"] = "1.2"
    v12_path = tmp_path / "generic_v12.yaml"
    v12_path.write_text(yaml.safe_dump(raw_v12, sort_keys=False), encoding="utf-8")
    v12_spec = AircraftSpec.from_yaml(v12_path)
    assert v12_spec.schema_version == "1.2"

    b_v11 = solver.solve_single(legacy_spec, mode="L0", caliber="limit")
    b_v12 = solver.solve_single(v12_spec, mode="L0", caliber="limit")
    kpis_11 = _flatten_numeric_kpis(b_v11)
    kpis_12 = _flatten_numeric_kpis(b_v12)
    assert len(kpis_11) >= 30
    for key, val_11 in kpis_11.items():
        assert kpis_12[key] == pytest.approx(val_11, rel=1e-12, abs=1e-12)

    # When external --data-dir is configured via VORTRA_DATA_DIR, verify external L0 Golden Master < 0.1%
    from test_l0_golden import GOLDEN_PATH, PRIVATE_CONFIG_PATH

    if (
        GOLDEN_PATH is not None
        and PRIVATE_CONFIG_PATH is not None
        and GOLDEN_PATH.exists()
        and PRIVATE_CONFIG_PATH.exists()
    ):
        golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        ext_spec = AircraftSpec.from_yaml(PRIVATE_CONFIG_PATH)
        assert ext_spec.schema_version == "1.1"
        assert ext_spec.extensions == {}
        tol_rel = float(golden.get("tolerance_rel", 0.001))
        ext_bundle = solver.solve_single(ext_spec, mode="L0", caliber="limit")
        ext_kpis = _flatten_numeric_kpis(ext_bundle)
        invariant = golden.get("invariant", {})
        limit_keys = [k for k in golden if k.startswith("limit")]
        limit_block = golden.get(limit_keys[0], {}) if limit_keys else {}
        for key, ref_val in {**invariant, **limit_block}.items():
            if isinstance(ref_val, (int, float)) and not isinstance(ref_val, bool):
                rel_err = abs(ext_kpis[key] - float(ref_val)) / max(abs(float(ref_val)), 1e-12)
                assert rel_err < tol_rel


def test_tsch02_extensions_lossless_roundtrip_and_to_yaml_upgrade(tmp_path: Path) -> None:
    """T-SCH-02: v1.2 extensions pass losslessly through from_yaml/solve_single/to_yaml; 1.1 upgrades on non-empty extensions."""
    raw = yaml.safe_load(FIXTURE_YAML.read_text(encoding="utf-8"))
    raw["schema_version"] = "1.2"
    raw["extensions"] = {
        "vortra_cad": {"fillet_mm": 2.5, "tags": ["spar", "rib"], "enabled": True},
        "vortra_agent": {"dag_id": "n1", "meta": {"depth": 3, "note": None}},
    }
    in_path = tmp_path / "v12_ext.yaml"
    in_path.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")

    spec = AircraftSpec.from_yaml(in_path)
    assert spec.schema_version == "1.2"
    assert spec.extensions == raw["extensions"]

    bundle = solver.solve_single(spec, mode="L1", caliber="limit")
    assert bundle.redlines.hard_checks

    out_path = tmp_path / "v12_out.yaml"
    spec.to_yaml(out_path)
    reloaded = AircraftSpec.from_yaml(out_path)
    assert reloaded.schema_version == "1.2"
    assert reloaded.extensions == raw["extensions"]

    # to_yaml upgrades "1.1" -> "1.2" when extensions is non-empty
    legacy_with_ext = AircraftSpec.from_yaml(FIXTURE_YAML)
    assert legacy_with_ext.schema_version == "1.1"
    legacy_upgraded = legacy_with_ext.model_copy(update={"extensions": {"vortra_cad": {"fillet_mm": 2.5}}})
    upgraded_path = tmp_path / "upgraded.yaml"
    legacy_upgraded.to_yaml(upgraded_path)
    reloaded_upgraded = AircraftSpec.from_yaml(upgraded_path)
    assert reloaded_upgraded.schema_version == "1.2"
    assert reloaded_upgraded.extensions == {"vortra_cad": {"fillet_mm": 2.5}}

    # Empty extensions preserves "1.1"
    plain_path = tmp_path / "plain_v11.yaml"
    legacy_with_ext.to_yaml(plain_path)
    assert AircraftSpec.from_yaml(plain_path).schema_version == "1.1"


def test_tsch03_invalid_extensions_and_schema_version_rejected(tmp_path: Path) -> None:
    """T-SCH-03: Invalid extensions payloads and invalid schema_version raise ValidationError/PhysicsValidationError."""
    base_wing = WingSpec(span_m=1.8, aspect_ratio=6.0)

    # 1. Invalid namespace key (spaces/punctuation/uppercase/leading digit)
    for bad_ns in ("bad key!", "BadKey", "1abc", ""):
        with pytest.raises((ValidationError, PhysicsValidationError)):
            AircraftSpec(wing=base_wing, extensions={bad_ns: {"a": 1}})

    # 2. Namespace key length > 64
    with pytest.raises((ValidationError, PhysicsValidationError)):
        AircraftSpec(wing=base_wing, extensions={"a" * 65: {"a": 1}})

    # 3. Non-dict namespace value
    for bad_val in ([1, 2], "scalar", 42, None):
        with pytest.raises((ValidationError, PhysicsValidationError)):
            AircraftSpec(wing=base_wing, extensions={"vortra_cad": bad_val})  # type: ignore[dict-item]

    # 4. Non-finite floats (NaN, +Inf, -Inf)
    for bad_float in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises((ValidationError, PhysicsValidationError)):
            AircraftSpec(wing=base_wing, extensions={"vortra_cad": {"val": bad_float}})

    # 5. Non-JSON-primitive datetime / bytes / set
    for bad_obj in (dt.datetime.now(dt.UTC), dt.date.today(), b"raw", {1, 2}):
        with pytest.raises((ValidationError, PhysicsValidationError)):
            AircraftSpec(wing=base_wing, extensions={"vortra_cad": {"ts": bad_obj}})

    # 6. Non-string inner dict key
    with pytest.raises((ValidationError, PhysicsValidationError)):
        AircraftSpec(wing=base_wing, extensions={"vortra_cad": {"nested": {1: "bad"}}})

    # 7. Nesting depth > 8 (top-level extensions=0, namespace=1, ... depth 9 fails; depth 8 passes)
    node_depth_8: dict[str, Any] = {"leaf": 1}
    for _ in range(6):
        node_depth_8 = {"n": node_depth_8}
    ok_spec = AircraftSpec(wing=base_wing, extensions={"vortra_cad": node_depth_8})
    assert ok_spec.schema_version == "1.2"

    node_depth_9 = {"too_deep": node_depth_8}
    with pytest.raises((ValidationError, PhysicsValidationError)):
        AircraftSpec(wing=base_wing, extensions={"vortra_cad": node_depth_9})

    # 8. Serialized UTF-8 size > 65536 bytes
    big_payload = {"blob": "x" * 65530}
    with pytest.raises((ValidationError, PhysicsValidationError)):
        AircraftSpec(wing=base_wing, extensions={"vortra_cad": big_payload})

    # 9. Invalid explicit schema_version in YAML must NOT be backfilled
    for bad_ver in ("1.0", "2.0", None):
        raw = yaml.safe_load(FIXTURE_YAML.read_text(encoding="utf-8"))
        raw["schema_version"] = bad_ver
        bad_yaml = tmp_path / f"bad_ver_{bad_ver}.yaml"
        bad_yaml.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        with pytest.raises((ValidationError, PhysicsValidationError)):
            AircraftSpec.from_yaml(bad_yaml)


def test_tsch04_auto_sized_provenance_taint_and_exporters(tmp_path: Path) -> None:
    """T-SCH-04: 'auto-sized' runs solve_single (scalar fallback), export_html, and export_xlsx cleanly."""
    assert solver._PROVENANCE_TAINT_WEIGHT["auto-sized"] == pytest.approx(0.75)

    # Untouched baseline v1.1 spec preserves exact baseline taint_pct
    base_spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    base_bundle = solver.solve_single(base_spec, mode="L1", caliber="limit")
    assert base_bundle.taint_pct is not None
    base_inputs = {k for k in base_bundle.taint_breakdown if k.startswith("input.")}
    assert len(base_inputs) == 19
    assert "input.wing.x_spar_m" not in base_bundle.taint_breakdown

    v12_untouched = base_spec.model_copy(update={"schema_version": "1.2"})
    v12_untouched_bundle = solver.solve_single(v12_untouched, mode="L1", caliber="limit")
    assert v12_untouched_bundle.taint_pct == pytest.approx(base_bundle.taint_pct, rel=1e-12, abs=1e-12)

    # Spec with auto-sized on wing.span_m (batch-compatible) and wing.x_spar_m (non-batch -> scalar fallback)
    auto_spec = base_spec.model_copy(
        update={"provenance": {"wing.span_m": "auto-sized", "wing.x_spar_m": "auto-sized"}}
    )
    auto_bundle = solver.solve_single(auto_spec, mode="L1", caliber="limit")
    assert auto_bundle.taint_pct is not None
    assert "input.wing.x_spar_m" in auto_bundle.taint_breakdown
    assert "sensitivity.wing.x_spar_m" in auto_bundle.taint_breakdown

    # Weight check on wing.span_m: measured (0.0) < auto-sized (0.75) < assumed (1.0)
    b_meas = solver.solve_single(
        base_spec.model_copy(update={"provenance": {"wing.span_m": "measured"}}),
        mode="L1",
        caliber="limit",
    )
    b_auto_span = solver.solve_single(
        base_spec.model_copy(update={"provenance": {"wing.span_m": "auto-sized"}}),
        mode="L1",
        caliber="limit",
    )
    b_assm = solver.solve_single(
        base_spec.model_copy(update={"provenance": {"wing.span_m": "assumed"}}),
        mode="L1",
        caliber="limit",
    )
    assert b_meas.taint_pct is not None and b_auto_span.taint_pct is not None and b_assm.taint_pct is not None
    assert b_meas.taint_pct < b_auto_span.taint_pct < b_assm.taint_pct

    # Extra auto-sized levers (tail.volume_h, spar_od_m, spar_thickness_m) and tailless exclusion
    all_auto_spec = base_spec.model_copy(
        update={
            "provenance": {
                "wing.span_m": "auto-sized",
                "wing.aspect_ratio": "auto-sized",
                "wing.x_spar_m": "auto-sized",
                "tail.volume_h": "auto-sized",
                "structure.spar_od_m": "auto-sized",
                "structure.spar_thickness_m": "auto-sized",
            }
        }
    )
    all_auto_bundle = solver.solve_single(all_auto_spec, mode="L1", caliber="limit")
    assert "input.tail.volume_h" in all_auto_bundle.taint_breakdown
    assert "input.structure.spar_od_m" in all_auto_bundle.taint_breakdown
    assert "input.structure.spar_thickness_m" in all_auto_bundle.taint_breakdown

    tailless_auto = all_auto_spec.model_copy(
        update={"tail": all_auto_spec.tail.model_copy(update={"tail_type": "tailless"})}
    )
    tailless_bundle = solver.solve_single(tailless_auto, mode="L1", caliber="limit")
    assert "input.tail.volume_h" not in tailless_bundle.taint_breakdown

    # export_html and export_xlsx handle "auto-sized" (spec.provenance + bom_items) with zero KeyError
    bom_with_auto = [
        it.model_copy(update={"provenance": "auto-sized"}) if idx == 0 else it
        for idx, it in enumerate(auto_spec.bom_items)
    ]
    auto_export_spec = auto_spec.model_copy(update={"bom_items": bom_with_auto})

    html_path = tmp_path / "auto_sized_report.html"
    html_text = export_html(
        auto_export_spec, out_path=html_path, bundle=auto_bundle, mode="L1", caliber="limit"
    )
    assert html_path.exists()
    assert "<!DOCTYPE html>" in html_text
    assert str(auto_bundle.taint_pct) in html_text

    xlsx_path = tmp_path / "auto_sized_audit.xlsx"
    out_xlsx = export_xlsx(
        auto_export_spec, xlsx_path, bundle=auto_bundle, mode="L1", caliber="limit"
    )
    assert out_xlsx.exists() and out_xlsx.stat().st_size > 0
    import openpyxl

    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    try:
        assert wb["01_KPI_Summary"]["H2"].value == pytest.approx(auto_bundle.taint_pct)
    finally:
        wb.close()

    # Legacy v1.1 spec with 'auto-sized' provenance and empty extensions upgrades schema_version '1.1'->'1.2'
    v11_auto = base_spec.model_copy(
        update={
            "schema_version": "1.1",
            "extensions": {},
            "provenance": {"wing.span_m": "auto-sized"},
        }
    )
    out_v11_yaml = tmp_path / "v11_auto_upgraded.yaml"
    v11_auto.to_yaml(out_v11_yaml)
    import yaml

    dumped = yaml.safe_load(out_v11_yaml.read_text(encoding="utf-8"))
    assert dumped["schema_version"] == "1.2"
    assert v11_auto.to_yaml_dict()["schema_version"] == "1.2"

    # Also verify /api/spec/to-yaml upgrades v1.1 -> v1.2 when 'auto-sized' is present
    import socket
    import threading
    import time
    import urllib.request

    import uvicorn

    from vortra_core.web.app import create_app

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    app = create_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{port}"
        dl = time.monotonic() + 10.0
        while time.monotonic() < dl:
            try:
                with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.05)

        req = urllib.request.Request(
            f"{base_url}/api/spec/to-yaml",
            data=json.dumps({"spec": v11_auto.model_dump(mode="json")}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            assert resp.status == 200
            body_yaml = resp.read().decode("utf-8")
        assert yaml.safe_load(body_yaml)["schema_version"] == "1.2"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
