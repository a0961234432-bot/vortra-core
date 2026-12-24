"""Gate A black-box tests: L0 dual-caliber Golden Master regression and L1 delta audit.

Private Golden Master data is never stored in vortra-core; private tests read
from VORTRA_DATA_DIR when explicitly set and skip cleanly otherwise.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

FIXTURE_YAML = Path(__file__).parent / "fixtures" / "generic_uav.yaml"
_RAW_DATA_DIR = os.environ.get("VORTRA_DATA_DIR")
DATA_DIR: Path | None = Path(_RAW_DATA_DIR) if _RAW_DATA_DIR else None
GOLDEN_PATH: Path | None = (DATA_DIR / "tests" / "golden_v10_0_1.json") if DATA_DIR else None
PRIVATE_CONFIG_PATH: Path | None = (DATA_DIR / "configs" / "a4.yaml") if DATA_DIR else None


def _flatten_bundle_kpis(bundle: Any) -> dict[str, float]:
    """Extract all numeric scalar KPIs across SolveBundle submodels."""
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
    diag = getattr(bundle, "diagnostics", None)
    if isinstance(diag, dict):
        for k, v in diag.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                flat[k] = float(v)
    return flat


def _extract_status_flags(bundle: Any) -> dict[str, str]:
    """Extract redline and diagnostic symbol -> status map from SolveBundle."""
    flags: dict[str, str] = {}
    redlines = getattr(bundle, "redlines", None)
    if redlines is None:
        return flags
    for check in (*redlines.hard_checks, *redlines.diagnostic_checks):
        flags[check.symbol] = check.status.upper()
    return flags


def test_generic_fixture_l0_and_l1_delta_audit(tmp_path: Path) -> None:
    """Self-contained L0 vs L1 solve and delta_audit.md generation on generic fixture."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(FIXTURE_YAML)
    bundle_l0 = solver.solve_single(spec, mode="L0", caliber="limit")
    bundle_l1 = solver.solve_single(spec, mode="L1", caliber="limit")

    kpis_l0 = _flatten_bundle_kpis(bundle_l0)
    kpis_l1 = _flatten_bundle_kpis(bundle_l1)
    assert len(kpis_l0) >= 30
    assert len(kpis_l1) >= 30

    audit_path = tmp_path / "delta_audit.md"
    md_text = solver.render_delta_audit_markdown(spec, out_path=audit_path)
    assert audit_path.exists()
    content = md_text or audit_path.read_text(encoding="utf-8")
    assert "#" in content and len(content.strip()) > 100


@pytest.mark.skipif(
    not (
        GOLDEN_PATH is not None
        and PRIVATE_CONFIG_PATH is not None
        and GOLDEN_PATH.exists()
        and PRIVATE_CONFIG_PATH.exists()
    ),
    reason="External private golden baseline and config not present (set VORTRA_DATA_DIR)",
)
@pytest.mark.parametrize("caliber", ["bom", "limit"])
def test_l0_dual_caliber_golden_master_residual(caliber: str) -> None:
    """Verify L0 compatibility mode matches dual-caliber golden baseline within < 0.1%."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    assert GOLDEN_PATH is not None and PRIVATE_CONFIG_PATH is not None
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    spec = AircraftSpec.from_yaml(PRIVATE_CONFIG_PATH)

    bundle = solver.solve_single(spec, mode="L0", caliber=caliber)
    kpis = _flatten_bundle_kpis(bundle)

    tol_rel = float(golden.get("tolerance_rel", 0.001))
    invariant_block = golden.get("invariant", {})
    assert isinstance(invariant_block, dict)

    if caliber == "bom":
        caliber_block = golden.get("bom_des") or golden.get("bom")
    else:
        limit_keys = [k for k in golden if k.startswith("limit")]
        caliber_block = golden.get(limit_keys[0]) if limit_keys else golden.get("limit")
    assert isinstance(caliber_block, dict) and len(caliber_block) > 0, (
        f"Missing caliber block for {caliber!r} in golden JSON"
    )

    merged_ref = {**invariant_block, **caliber_block}
    compared = 0
    for key, ref_val in merged_ref.items():
        if not isinstance(ref_val, (int, float)) or isinstance(ref_val, bool):
            continue
        assert key in kpis, f"Missing expected golden KPI {key!r} in SolveBundle"
        got_val = kpis[key]
        rel_err = abs(got_val - float(ref_val)) / max(abs(float(ref_val)), 1e-12)
        assert rel_err < tol_rel, (
            f"[{caliber}] KPI {key} residual {rel_err:.4%} >= {tol_rel:.4%} "
            f"(got={got_val}, ref={ref_val})"
        )
        compared += 1

    expected_count = 30 if caliber == "bom" else 53
    assert compared >= expected_count, f"Too few golden KPIs matched for caliber={caliber}: {compared}"


@pytest.mark.skipif(
    not (
        GOLDEN_PATH is not None
        and PRIVATE_CONFIG_PATH is not None
        and GOLDEN_PATH.exists()
        and PRIVATE_CONFIG_PATH.exists()
    ),
    reason="External private golden baseline and config not present (set VORTRA_DATA_DIR)",
)
def test_l0_preserves_open_baseline_warnings() -> None:
    """Verify the 3 known baseline open warnings remain truthfully flagged (never green)."""
    from vortra_core.physics import solver
    from vortra_core.schema.aircraft import AircraftSpec

    assert PRIVATE_CONFIG_PATH is not None
    spec = AircraftSpec.from_yaml(PRIVATE_CONFIG_PATH)
    bundle = solver.solve_single(spec, mode="L0", caliber="limit")
    flags = _extract_status_flags(bundle)

    for sym in ("SF_skin,90", "I_sag,pk", "V_s,S2"):
        assert sym in flags, f"Missing expected redline/diagnostic symbol {sym}"
        assert flags[sym] in {"WARN", "FAIL"}, (
            f"Baseline open warning {sym} must not be masked as PASS: {flags[sym]}"
        )


@pytest.mark.skipif(
    not (PRIVATE_CONFIG_PATH is not None and PRIVATE_CONFIG_PATH.exists()),
    reason="External private config not present (set VORTRA_DATA_DIR)",
)
def test_l1_delta_audit_attribution_on_private_config(tmp_path: Path) -> None:
    """Verify L1 audit CLI emits per-item physical attribution markdown on private config."""
    assert PRIVATE_CONFIG_PATH is not None
    out_md = tmp_path / "delta_audit.md"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "vortra_core.cli",
            "audit",
            str(PRIVATE_CONFIG_PATH),
            "--out",
            str(out_md),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert out_md.exists()
    text = out_md.read_text(encoding="utf-8")
    for keyword in ("Mrowczynski", "Nita", "Schrenk", "ASTM", "Traub"):
        assert keyword.lower() in text.lower(), f"delta_audit.md missing attribution for {keyword}"
