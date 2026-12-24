"""Append-only Gate 3 calibration log store and dual-track k_cal lookup."""

from __future__ import annotations

import json
import math
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vortra_core.exceptions import (
    AppendOnlyViolationError,
    CalibrationDriftWarning,
    PhysicsValidationError,
)

Gate3Status = Literal["GREEN", "YELLOW", "RED", "PASS", "WARN", "FAIL"]


class Gate3LogEntry(BaseModel):
    """Schema for a single append-only Gate 3 experimental log record."""

    model_config = ConfigDict(extra="forbid")

    entry_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    id: str
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    config_id: str
    predicted: float
    measured: float
    unit: str = ""
    tolerance_spec: str = ""
    status: Gate3Status = "GREEN"
    k_cal: float | None = None
    operator: str = ""
    notes: str = ""
    subsystem: str = ""
    kpi: str = ""

    @model_validator(mode="after")
    def _validate_numbers(self) -> Gate3LogEntry:
        if not self.entry_id.strip():
            raise PhysicsValidationError("Gate3LogEntry.entry_id must be non-empty")
        if not self.id.strip():
            raise PhysicsValidationError("Gate3LogEntry.id must be non-empty")
        if not self.config_id.strip():
            raise PhysicsValidationError("Gate3LogEntry.config_id must be non-empty")

        pred = float(self.predicted)
        meas = float(self.measured)
        if not math.isfinite(pred):
            raise PhysicsValidationError(f"Gate3LogEntry.predicted must be finite, got {pred}")
        if not math.isfinite(meas):
            raise PhysicsValidationError(f"Gate3LogEntry.measured must be finite, got {meas}")

        if self.k_cal is None:
            if abs(pred) <= 1e-15:
                raise PhysicsValidationError(
                    "Cannot compute k_cal = measured / predicted when predicted == 0"
                )
            kcal = meas / pred
        else:
            kcal = float(self.k_cal)
            if not math.isfinite(kcal):
                raise PhysicsValidationError(f"Gate3LogEntry.k_cal must be finite, got {kcal}")

        object.__setattr__(self, "predicted", pred)
        object.__setattr__(self, "measured", meas)
        object.__setattr__(self, "k_cal", kcal)
        return self

    def is_drift_warning(self, threshold: float = 0.15) -> bool:
        kcal = 1.0 if self.k_cal is None else float(self.k_cal)
        return abs(kcal - 1.0) > threshold

    def to_drift_warning(self, threshold: float = 0.15) -> CalibrationDriftWarning | None:
        kcal = 1.0 if self.k_cal is None else float(self.k_cal)
        if abs(kcal - 1.0) <= threshold:
            return None
        param = self.kpi or self.id
        return CalibrationDriftWarning(
            code="CALIBRATION_DRIFT_WARN",
            message=(
                f"[{self.config_id} | {self.id}] {param} k_cal={kcal:.4f} "
                f"deviates >{threshold*100:.0f}% from 1.0"
            ),
            subsystem=self.subsystem,
            parameter=param,
            value=kcal,
            bounds=(1.0 - threshold, 1.0 + threshold),
        )


class CalibrationStore:
    """Append-only manager for gate3_logs.jsonl and dual-track k_cal lookups."""

    def __init__(self, log_path: str | Path) -> None:
        self.log_path = Path(log_path)
        self._known_lines: list[str] = []
        self._known_entry_ids: set[str] = set()
        self._known_size_bytes: int = 0
        if self.log_path.exists():
            self._sync_from_disk(initial=True)

    def _read_disk_lines(self) -> tuple[list[str], int]:
        if not self.log_path.exists():
            return [], 0
        raw_bytes = self.log_path.read_bytes()
        text = raw_bytes.decode("utf-8")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return lines, len(raw_bytes)

    def _sync_from_disk(self, *, initial: bool = False) -> list[Gate3LogEntry]:
        lines, size_bytes = self._read_disk_lines()
        if not initial:
            if size_bytes < self._known_size_bytes or len(lines) < len(self._known_lines):
                raise AppendOnlyViolationError(
                    f"Append-only violation: '{self.log_path}' was truncated or shrunk"
                )
            if lines[: len(self._known_lines)] != self._known_lines:
                raise AppendOnlyViolationError(
                    f"Append-only violation: existing records in '{self.log_path}' were modified"
                )

        entries: list[Gate3LogEntry] = []
        seen_ids: set[str] = set()
        for idx, line in enumerate(lines, start=1):
            try:
                payload = json.loads(line)
                entry = Gate3LogEntry.model_validate(payload)
            except Exception as exc:
                raise PhysicsValidationError(
                    f"Malformed JSONL record at line {idx} in '{self.log_path}': {exc}"
                ) from exc
            if entry.entry_id in seen_ids:
                raise AppendOnlyViolationError(
                    f"Duplicate entry_id '{entry.entry_id}' detected in '{self.log_path}'"
                )
            seen_ids.add(entry.entry_id)
            entries.append(entry)

        self._known_lines = lines
        self._known_entry_ids = seen_ids
        self._known_size_bytes = size_bytes
        return entries

    def verify_integrity(self) -> list[Gate3LogEntry]:
        """Verify existing lines have not been modified/truncated/duplicated and return all entries."""
        if not self.log_path.exists():
            if self._known_size_bytes > 0 or self._known_lines:
                raise AppendOnlyViolationError(
                    f"Append-only violation: '{self.log_path}' was deleted"
                )
            return []
        return self._sync_from_disk(initial=False)

    def append(
        self,
        entry: Gate3LogEntry | Mapping[str, Any],
        *,
        overwrite: bool = False,
    ) -> tuple[Gate3LogEntry, CalibrationDriftWarning | None]:
        """Append a single Gate3LogEntry to gate3_logs.jsonl without mutating prior lines."""
        if overwrite:
            raise AppendOnlyViolationError(
                "overwrite=True is forbidden: gate3_logs.jsonl is strictly append-only"
            )

        self.verify_integrity()

        if isinstance(entry, Gate3LogEntry):
            record = entry
        elif isinstance(entry, Mapping):
            record = Gate3LogEntry.model_validate(dict(entry))
        else:
            raise PhysicsValidationError(f"Unsupported entry type: {type(entry).__name__}")

        if record.entry_id in self._known_entry_ids:
            raise AppendOnlyViolationError(
                f"Duplicate entry_id '{record.entry_id}': append-only log forbids overwriting entries"
            )

        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(record.model_dump(mode="json"), ensure_ascii=False)
        with self.log_path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(serialized + "\n")
            fh.flush()

        self._sync_from_disk(initial=False)
        return record, record.to_drift_warning()

    def record(
        self,
        *,
        id: str,
        config_id: str,
        predicted: float,
        measured: float,
        unit: str = "",
        tolerance_spec: str = "",
        status: Gate3Status = "GREEN",
        k_cal: float | None = None,
        operator: str = "",
        notes: str = "",
        subsystem: str = "",
        kpi: str = "",
        entry_id: str | None = None,
        timestamp_utc: str | None = None,
        overwrite: bool = False,
    ) -> tuple[Gate3LogEntry, CalibrationDriftWarning | None]:
        """Build and append a Gate3LogEntry record."""
        kwargs: dict[str, Any] = {
            "id": id,
            "config_id": config_id,
            "predicted": predicted,
            "measured": measured,
            "unit": unit,
            "tolerance_spec": tolerance_spec,
            "status": status,
            "k_cal": k_cal,
            "operator": operator,
            "notes": notes,
            "subsystem": subsystem,
            "kpi": kpi,
        }
        if entry_id is not None:
            kwargs["entry_id"] = entry_id
        if timestamp_utc is not None:
            kwargs["timestamp_utc"] = timestamp_utc
        return self.append(kwargs, overwrite=overwrite)

    def rewrite(self, *args: Any, **kwargs: Any) -> None:
        raise AppendOnlyViolationError("Rewriting gate3_logs.jsonl is forbidden")

    def delete(self, *args: Any, **kwargs: Any) -> None:
        raise AppendOnlyViolationError("Deleting entries from gate3_logs.jsonl is forbidden")

    def truncate(self, *args: Any, **kwargs: Any) -> None:
        raise AppendOnlyViolationError("Truncating gate3_logs.jsonl is forbidden")

    def clear(self, *args: Any, **kwargs: Any) -> None:
        raise AppendOnlyViolationError("Clearing gate3_logs.jsonl is forbidden")

    def list_entries(
        self,
        *,
        config_id: str | None = None,
        checklist_id: str | None = None,
        subsystem: str | None = None,
        kpi: str | None = None,
    ) -> list[Gate3LogEntry]:
        """Return matching Gate 3 entries in chronological append order."""
        entries = self.verify_integrity()
        out: list[Gate3LogEntry] = []
        for e in entries:
            if config_id is not None and e.config_id != config_id:
                continue
            if checklist_id is not None and e.id != checklist_id:
                continue
            if subsystem is not None and e.subsystem != subsystem:
                continue
            if kpi is not None and e.kpi != kpi:
                continue
            out.append(e)
        return out

    def has_entries(self, config_id: str, subsystem: str | None = None) -> bool:
        return len(self.list_entries(config_id=config_id, subsystem=subsystem)) > 0

    def get_k_cal(
        self,
        config_id: str,
        subsystem: str | None = None,
        kpi: str | None = None,
        checklist_id: str | None = None,
    ) -> float:
        """Look up latest k_cal multiplier (defaults to 1.0 if uncalibrated)."""
        matches = self.list_entries(
            config_id=config_id,
            checklist_id=checklist_id,
            subsystem=subsystem,
            kpi=kpi,
        )
        if not matches:
            return 1.0
        latest = matches[-1]
        return 1.0 if latest.k_cal is None else float(latest.k_cal)

    def get_k_cal_map(self, config_id: str, subsystem: str | None = None) -> dict[str, float]:
        """Return latest k_cal per KPI (or checklist id if kpi is empty) for a config/subsystem."""
        matches = self.list_entries(config_id=config_id, subsystem=subsystem)
        out: dict[str, float] = {}
        for entry in matches:
            key = entry.kpi.strip() if entry.kpi.strip() else entry.id
            if entry.k_cal is not None:
                out[key] = float(entry.k_cal)
        return out

    def apply_dual_track(
        self,
        predicted: float,
        config_id: str,
        subsystem: str | None = None,
        kpi: str | None = None,
        checklist_id: str | None = None,
    ) -> dict[str, Any]:
        """Return dual-track (predicted unchanged, k_cal, calibrated, warning)."""
        pred = float(predicted)
        if not math.isfinite(pred):
            raise PhysicsValidationError(f"predicted must be finite, got {pred}")
        matches = self.list_entries(
            config_id=config_id,
            checklist_id=checklist_id,
            subsystem=subsystem,
            kpi=kpi,
        )
        if not matches:
            return {
                "predicted": pred,
                "k_cal": 1.0,
                "calibrated": pred,
                "warning": None,
            }
        latest = matches[-1]
        kcal = 1.0 if latest.k_cal is None else float(latest.k_cal)
        return {
            "predicted": pred,
            "k_cal": kcal,
            "calibrated": pred * kcal,
            "warning": latest.to_drift_warning(),
        }
