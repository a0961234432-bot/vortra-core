"""Gate D compliance tests: zero GPL/LGPL dependencies and private-keyword IP blacklist scan."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

_SCAN_DIRS = ("src", "tests", ".agents")
_SCAN_ROOT_FILES = (
    "README.md",
    "AGY_IMPLEMENTATION_PLAN.md",
    "AGENTS.md",
    "launch_workbench.sh",
    "pyproject.toml",
    "LICENSE",
)
_TEXT_EXTS = {
    ".py",
    ".yaml",
    ".yml",
    ".json",
    ".csv",
    ".md",
    ".toml",
    ".html",
    ".js",
    ".css",
    ".txt",
    ".sh",
}


def _pip_licenses_exe() -> Path:
    exe_name = "pip-licenses.exe" if os.name == "nt" else "pip-licenses"
    candidate = Path(sys.executable).resolve().parent / exe_name
    if candidate.exists():
        return candidate
    return Path(exe_name)


def test_zero_gpl_or_lgpl_dependencies() -> None:
    """Verify MIT/BSD/Apache-2.0/PSF only across .venv via pip-licenses (0 GPL/LGPL)."""
    pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'license = "MIT"' in pyproject_text
    assert "MIT License" in (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")

    raw = subprocess.check_output(
        [str(_pip_licenses_exe()), "--format=json"],
        text=True,
        encoding="utf-8",
    )
    packages = json.loads(raw)
    assert len(packages) >= 10

    forbidden: list[str] = []
    for pkg in packages:
        name = str(pkg["Name"])
        lic_full = str(pkg["License"])
        lic_head = lic_full.splitlines()[0].upper() if lic_full else ""

        if any(tok in lic_head for tok in ("GPL", "LGPL", "AGPL")):
            forbidden.append(f"{name}: {lic_head}")
            continue

        # Inspect any bundled sub-component License: declarations
        # (allow GCC-exception-3.1 and scipy's bundled Linux libquadmath runtime only)
        current_component = ""
        for line in lic_full.splitlines():
            m_name = re.match(r"^\s*Name:\s*(.+)$", line, flags=re.IGNORECASE)
            if m_name:
                current_component = m_name.group(1).strip()
                continue
            m_lic = re.match(r"^\s*License:\s*(.+)$", line, flags=re.IGNORECASE)
            if not m_lic:
                continue
            sub_lic = m_lic.group(1).strip()
            up = sub_lic.upper()
            if any(tok in up for tok in ("GPL", "LGPL", "AGPL")):
                if "GCC-EXCEPTION-3.1" in up:
                    continue
                if (
                    name.lower() == "scipy"
                    and "quadmath" in current_component.lower()
                    and "LGPL-2.1" in up
                ):
                    continue
                comp_label = f"{current_component} ({sub_lic})" if current_component else sub_lic
                forbidden.append(f"{name}: bundled {comp_label}")

    assert not forbidden, f"Forbidden GPL/LGPL dependencies detected: {forbidden}"


def _resolve_forbidden_tokens_file() -> Path | None:
    explicit = os.environ.get("VORTRA_FORBIDDEN_TOKENS_FILE")
    if explicit:
        return Path(explicit)
    data_dir = os.environ.get("VORTRA_DATA_DIR")
    if data_dir:
        candidate = Path(data_dir) / "tests" / "forbidden_tokens.json"
        if candidate.exists():
            return candidate
    return None


def test_private_keyword_ip_blacklist_scan() -> None:
    """Scan public vortra-core repository using an external forbidden-tokens JSON file."""
    tokens_path = _resolve_forbidden_tokens_file()
    if tokens_path is None or not tokens_path.exists():
        pytest.skip(
            "External forbidden tokens file not configured via VORTRA_FORBIDDEN_TOKENS_FILE or VORTRA_DATA_DIR"
        )
    raw_tokens = json.loads(tokens_path.read_text(encoding="utf-8"))
    if not isinstance(raw_tokens, dict) or not raw_tokens:
        pytest.fail(f"Forbidden tokens file must be a non-empty JSON object: {tokens_path}")
    patterns = {str(label): str(tok).lower() for label, tok in raw_tokens.items()}

    files_to_scan: list[Path] = [REPO_ROOT / f for f in _SCAN_ROOT_FILES if (REPO_ROOT / f).exists()]
    for sub in _SCAN_DIRS:
        root = REPO_ROOT / sub
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or ".egg-info" in path.parts:
                continue
            if path.suffix.lower() in _TEXT_EXTS:
                files_to_scan.append(path)

    hits: list[str] = []
    for path in files_to_scan:
        rel = path.relative_to(REPO_ROOT).as_posix()
        content_lower = path.read_text(encoding="utf-8", errors="ignore").lower()
        for label, token in patterns.items():
            if token in content_lower:
                hits.append(f"{rel} matched [{label}]")

    assert not hits, f"IP isolation breach — private keywords found in vortra-core: {hits}"
