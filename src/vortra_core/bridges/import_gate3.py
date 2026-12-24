"""Lossless Gate3_Exchange importer from .xlsx back into Gate3LogEntry & CalibrationStore."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from vortra_core.calibration.store import CalibrationStore, Gate3LogEntry, Gate3Status
from vortra_core.exceptions import PhysicsValidationError

_HEADER_ALIASES: dict[str, str] = {
    "entry_id": "entry_id",
    "id": "id",
    "checklist_id": "id",
    "timestamp_utc": "timestamp_utc",
    "config_id": "config_id",
    "config": "config_id",
    "subsystem": "subsystem",
    "gate": "subsystem",
    "kpi": "kpi",
    "item_name": "kpi",
    "predicted": "predicted",
    "measured": "measured",
    "unit": "unit",
    "tolerance_spec": "tolerance_spec",
    "tolerance": "tolerance_spec",
    "status": "status",
    "k_cal": "k_cal",
    "operator": "operator",
    "notes": "notes",
}

_VALID_STATUSES: frozenset[str] = frozenset({"GREEN", "YELLOW", "RED", "PASS", "WARN", "FAIL"})


def _as_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _as_float(val: Any, field_name: str, row_idx: int) -> float:
    if isinstance(val, bool) or val is None or (isinstance(val, str) and not val.strip()):
        raise PhysicsValidationError(
            f"Gate3_Exchange row {row_idx} field '{field_name}' must be a finite number, got {val!r}"
        )
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise PhysicsValidationError(
            f"Gate3_Exchange row {row_idx} field '{field_name}' invalid float: {val!r}"
        ) from exc
    if not math.isfinite(num):
        raise PhysicsValidationError(
            f"Gate3_Exchange row {row_idx} field '{field_name}' must be finite, got {num}"
        )
    return num


def _entries_equivalent(a: Gate3LogEntry, b: Gate3LogEntry) -> bool:
    return (
        a.id == b.id
        and a.config_id == b.config_id
        and a.subsystem == b.subsystem
        and a.kpi == b.kpi
        and math.isclose(a.predicted, b.predicted, rel_tol=0.0, abs_tol=1e-15)
        and math.isclose(a.measured, b.measured, rel_tol=0.0, abs_tol=1e-15)
        and a.unit == b.unit
        and a.tolerance_spec == b.tolerance_spec
        and a.status == b.status
        and (
            (a.k_cal is None and b.k_cal is None)
            or (
                a.k_cal is not None
                and b.k_cal is not None
                and math.isclose(a.k_cal, b.k_cal, rel_tol=0.0, abs_tol=1e-15)
            )
        )
        and a.operator == b.operator
        and a.notes == b.notes
    )


def import_gate3(
    xlsx_path: str | Path,
    store: CalibrationStore | None = None,
    *,
    default_config_id: str | None = None,
    sheet_name: str = "Gate3_Exchange",
) -> list[Gate3LogEntry]:
    """Read Gate3_Exchange from an audit .xlsx workbook losslessly into Gate3LogEntry records.

    If ``store`` is provided, appends new or updated measured rows without mutating existing lines.
    """
    src = Path(xlsx_path)
    if not src.exists():
        raise FileNotFoundError(f"Workbook not found: {src}")

    wb_vals = load_workbook(src, data_only=True, read_only=True)
    wb_raw = load_workbook(src, data_only=False, read_only=True)
    try:
        if sheet_name not in wb_vals.sheetnames:
            raise PhysicsValidationError(
                f"Workbook '{src}' missing required sheet '{sheet_name}'"
            )

        ws_vals = wb_vals[sheet_name]
        ws_raw = wb_raw[sheet_name]
        rows_vals = list(ws_vals.iter_rows(values_only=True))
        rows_raw = list(ws_raw.iter_rows(values_only=True))
        if not rows_vals:
            return []

        raw_headers = rows_vals[0]
        col_map: dict[str, int] = {}
        for idx, hdr in enumerate(raw_headers):
            norm = _as_str(hdr).lower()
            canon = _HEADER_ALIASES.get(norm)
            if canon and canon not in col_map:
                col_map[canon] = idx

        for req in ("id", "predicted", "measured"):
            if req not in col_map:
                raise PhysicsValidationError(
                    f"Gate3_Exchange sheet missing required column '{req}' (found headers: {list(raw_headers)})"
                )

        def _cell(row_v: tuple[Any, ...], row_r: tuple[Any, ...], key: str) -> Any:
            idx = col_map.get(key)
            if idx is None or idx >= len(row_v):
                return None
            val = row_v[idx]
            if val is None and idx < len(row_r):
                raw_v = row_r[idx]
                if not (isinstance(raw_v, str) and raw_v.startswith("=")):
                    return raw_v
            return val

        entries: list[Gate3LogEntry] = []
        for r_idx in range(1, len(rows_vals)):
            row_v = rows_vals[r_idx]
            row_r = rows_raw[r_idx] if r_idx < len(rows_raw) else row_v
            if all(v is None or (isinstance(v, str) and not v.strip()) for v in row_v):
                continue

            meas_raw = _cell(row_v, row_r, "measured")
            if meas_raw is None or (isinstance(meas_raw, str) and not meas_raw.strip()):
                continue

            row_num = r_idx + 1
            checklist_id = _as_str(_cell(row_v, row_r, "id"))
            if not checklist_id:
                raise PhysicsValidationError(f"Gate3_Exchange row {row_num} has empty 'id'")

            cfg_id = _as_str(_cell(row_v, row_r, "config_id")) or (default_config_id or "default")
            predicted = _as_float(_cell(row_v, row_r, "predicted"), "predicted", row_num)
            measured = _as_float(meas_raw, "measured", row_num)

            kcal_raw = _cell(row_v, row_r, "k_cal")
            if (
                kcal_raw is None
                or (isinstance(kcal_raw, str) and (not kcal_raw.strip() or kcal_raw.strip().startswith("=")))
            ):
                k_cal: float | None = (measured / predicted) if abs(predicted) > 1e-15 else 1.0
            else:
                k_cal = _as_float(kcal_raw, "k_cal", row_num)
                if abs(predicted) > 1e-15:
                    recomputed = measured / predicted
                    if not math.isclose(k_cal, recomputed, rel_tol=1e-12, abs_tol=1e-12):
                        k_cal = recomputed

            status_str = _as_str(_cell(row_v, row_r, "status")).upper() or "GREEN"
            if status_str not in _VALID_STATUSES:
                raise PhysicsValidationError(
                    f"Gate3_Exchange row {row_num} invalid status '{status_str}'"
                )
            status: Gate3Status = status_str  # type: ignore[assignment]

            entry_id = _as_str(_cell(row_v, row_r, "entry_id")) or str(uuid.uuid4())
            ts = _as_str(_cell(row_v, row_r, "timestamp_utc")) or datetime.now(UTC).isoformat()

            entry = Gate3LogEntry(
                entry_id=entry_id,
                id=checklist_id,
                timestamp_utc=ts,
                config_id=cfg_id,
                subsystem=_as_str(_cell(row_v, row_r, "subsystem")),
                kpi=_as_str(_cell(row_v, row_r, "kpi")),
                predicted=predicted,
                measured=measured,
                unit=_as_str(_cell(row_v, row_r, "unit")),
                tolerance_spec=_as_str(_cell(row_v, row_r, "tolerance_spec")),
                status=status,
                k_cal=k_cal,
                operator=_as_str(_cell(row_v, row_r, "operator")),
                notes=_as_str(_cell(row_v, row_r, "notes")),
            )
            entries.append(entry)
    finally:
        wb_vals.close()
        wb_raw.close()

    if store is not None:
        existing = {e.entry_id: e for e in store.verify_integrity()}
        for entry in entries:
            prev = existing.get(entry.entry_id)
            if prev is None:
                store.append(entry)
                existing[entry.entry_id] = entry
            elif not _entries_equivalent(prev, entry):
                # Append updated measurement with a fresh entry_id (never mutate existing lines)
                updated = entry.model_copy(
                    update={
                        "entry_id": str(uuid.uuid4()),
                        "timestamp_utc": datetime.now(UTC).isoformat(),
                    }
                )
                store.append(updated)
                existing[updated.entry_id] = updated

    return entries
