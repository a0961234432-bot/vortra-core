"""CLI subcommands for Slice 2: ingest, gate3, and matrix."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from vortra_core.analysis.matrix import (
    compare_configs,
    compute_tw_ws_constraints,
    run_redteam_scenarios,
)
from vortra_core.calibration.ingestors import (
    ingest_aero_derivatives,
    ingest_flow5_polar,
    ingest_thrust_stand,
    ingest_wind_tunnel_csv,
)
from vortra_core.calibration.store import CalibrationStore
from vortra_core.exceptions import PhysicsValidationError
from vortra_core.schema.aircraft import AircraftSpec


def _cmd_ingest(args: argparse.Namespace) -> int:
    kind: str = args.kind
    csv_path: Path = args.csv_path
    payload: dict[str, Any]
    if kind == "flow5":
        ds = ingest_flow5_polar(csv_path)
        payload = {
            "kind": kind,
            "source_path": ds.source_path,
            "points": int(len(ds.alpha_deg)),
            "alpha_bounds": list(ds.alpha_bounds),
            "cl_bounds": list(ds.cl_bounds),
            "cl_max": ds.cl_max,
            "cd_min": ds.cd_min,
        }
    elif kind == "wind-tunnel":
        ds = ingest_wind_tunnel_csv(csv_path)
        payload = {
            "kind": kind,
            "source_path": ds.source_path,
            "points": int(len(ds.alpha_deg)),
            "alpha_bounds": list(ds.alpha_bounds),
            "cl_bounds": list(ds.cl_bounds),
            "cl_max": ds.cl_max,
            "cd_min": ds.cd_min,
        }
    elif kind == "thrust-stand":
        ts = ingest_thrust_stand(
            csv_path,
            diameter_m=args.diameter_m,
            rho_kg_m3=args.rho,
            eta_em=args.eta_em,
        )
        payload = {
            "kind": kind,
            "source_path": ts.source_path,
            "points": int(len(ts.j)),
            "j_bounds": list(ts.j_bounds),
            "diameter_m": ts.diameter_m,
            "rpm_nominal": ts.rpm_nominal,
            "eta_p_peak": float(max(ts.eta_p)),
        }
    else:
        ad = ingest_aero_derivatives(csv_path)
        payload = {
            "kind": kind,
            "source_path": ad.source_path,
            "points": int(len(ad.alpha_deg)),
            "alpha_bounds": list(ad.alpha_bounds),
            "cl_bounds": list(ad.cl_bounds),
        }

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Ingested {kind}: {payload['points']} pts from {payload['source_path']}")
        for k, v in payload.items():
            if k not in {"kind", "source_path", "points"}:
                print(f"  {k}: {v}")
    return 0


def _cmd_gate3(args: argparse.Namespace) -> int:
    store = CalibrationStore(args.log_path)
    if args.gate3_action == "list":
        entries = store.list_entries(
            config_id=args.config_id,
            subsystem=args.subsystem,
        )
        if args.json:
            print(
                json.dumps(
                    [e.model_dump(mode="json") for e in entries],
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Gate 3 log ({len(entries)} entries): {store.log_path}")
            for e in entries:
                print(
                    f"  [{e.id}] {e.config_id} | {e.kpi or '-'} | pred={e.predicted:.4g} "
                    f"meas={e.measured:.4g} {e.unit} | k_cal={e.k_cal:.4f} | {e.status}"
                )
        return 0

    entry, warn = store.record(
        id=args.id,
        config_id=args.config_id,
        predicted=args.predicted,
        measured=args.measured,
        unit=args.unit,
        tolerance_spec=args.tolerance,
        status=args.status,
        subsystem=args.subsystem,
        kpi=args.kpi,
        operator=args.operator,
        notes=args.notes,
    )
    out = {
        "entry": entry.model_dump(mode="json"),
        "drift_warning": warn.message if warn is not None else None,
    }
    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(
            f"Appended {entry.entry_id} ({entry.id} | {entry.config_id}): "
            f"k_cal={entry.k_cal:.4f}, status={entry.status}"
        )
        if warn is not None:
            print(f"  WARNING: {warn.message}")
    return 0


def _expand_config_paths(paths: list[Path]) -> list[Path]:
    resolved: list[Path] = []
    seen: set[Path] = set()
    for p in paths:
        if not p.exists():
            raise PhysicsValidationError(f"Config path not found: '{p}'")
        if p.is_dir():
            yaml_files = sorted(
                item
                for item in p.iterdir()
                if item.is_file() and item.suffix.lower() in (".yaml", ".yml")
            )
            if not yaml_files:
                raise PhysicsValidationError(f"No .yaml/.yml configs found in directory: '{p}'")
            candidates = yaml_files
        else:
            candidates = [p]
        for item in candidates:
            canon = item.resolve()
            if canon not in seen:
                seen.add(canon)
                resolved.append(item)
    return resolved


def _cmd_matrix(args: argparse.Namespace) -> int:
    try:
        config_paths = _expand_config_paths(list(args.configs))
    except PhysicsValidationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    specs = [AircraftSpec.from_yaml(p) for p in config_paths]
    mat = compare_configs(specs, mode=args.mode, caliber=args.caliber)
    out: dict[str, Any] = {"matrix": mat.model_dump(mode="json")}

    if args.redteam:
        out["redteam"] = [
            run_redteam_scenarios(s, mode=args.mode).model_dump(mode="json") for s in specs
        ]
    if args.constraints:
        out["constraints"] = [
            compute_tw_ws_constraints(
                s,
                ws_min_pa=args.ws_min,
                ws_max_pa=args.ws_max,
                bank_angle_deg=args.bank_angle,
                s_g_max_m=args.sg_max,
                mode=args.mode,
                caliber=args.caliber,
            ).model_dump(mode="json")
            for s in specs
        ]

    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(mat.to_markdown())
        if args.redteam:
            for rt in out["redteam"]:
                print(f"\n## Red-Team Scenarios ({rt['config_name']})")
                for sc in rt["scenarios"]:
                    print(
                        f"  {sc['scenario_id']}: Vs={sc['v_stall_ms']:.2f} m/s | "
                        f"t_real={sc['t_real_min']:.2f} min | ROC={sc['roc_s0_ms']:.2f} m/s | "
                        f"PASS={sc['hard_passed']}"
                    )
        if args.constraints:
            for cd in out["constraints"]:
                ws_op, tw_op = cd["operating_point"]
                print(
                    f"\n## T/W-W/S Constraints ({cd['config_name']}): "
                    f"op=(W/S={ws_op:.1f} Pa, T/W={tw_op:.3f}), "
                    f"W/S_stall={cd['ws_stall_pa']:.1f} Pa, feasible={cd['feasible_ws_range']}"
                )
    return 0


def register_calibration_subcommands(subparsers: Any) -> None:
    """Attach ingest, gate3, and matrix CLI subcommands."""
    p_ing = subparsers.add_parser("ingest", help="Ingest and validate L2/L3 experimental CSV datasets")
    p_ing.add_argument(
        "kind",
        choices=["flow5", "thrust-stand", "wind-tunnel", "aero-derivatives"],
        help="CSV dataset format",
    )
    p_ing.add_argument("csv_path", type=Path, help="Path to CSV file")
    p_ing.add_argument("--diameter-m", type=float, default=0.4064, help="Prop diameter [m] for thrust-stand")
    p_ing.add_argument("--rho", type=float, default=1.184, help="Air density [kg/m^3] for thrust-stand")
    p_ing.add_argument("--eta-em", type=float, default=0.84, help="Motor/ESC efficiency for thrust-stand")
    p_ing.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ing.set_defaults(func=_cmd_ingest)

    p_g3 = subparsers.add_parser("gate3", help="Append-only Gate 3 experimental log & k_cal store")
    g3_sub = p_g3.add_subparsers(dest="gate3_action", required=True)

    p_g3_list = g3_sub.add_parser("list", help="List Gate 3 log entries")
    p_g3_list.add_argument("log_path", type=Path, help="Path to gate3_logs.jsonl")
    p_g3_list.add_argument("--config-id", default=None, help="Filter by config_id")
    p_g3_list.add_argument("--subsystem", default=None, help="Filter by subsystem")
    p_g3_list.add_argument("--json", action="store_true", help="Emit JSON output")
    p_g3_list.set_defaults(func=_cmd_gate3)

    p_g3_log = g3_sub.add_parser("log", help="Append a new Gate 3 measurement record")
    p_g3_log.add_argument("log_path", type=Path, help="Path to gate3_logs.jsonl")
    p_g3_log.add_argument("--id", required=True, help="Checklist ID (e.g. G3-01)")
    p_g3_log.add_argument("--config-id", required=True, help="Aircraft config ID")
    p_g3_log.add_argument("--predicted", type=float, required=True, help="Predicted baseline value")
    p_g3_log.add_argument("--measured", type=float, required=True, help="Measured experimental value")
    p_g3_log.add_argument("--unit", default="", help="SI unit")
    p_g3_log.add_argument("--tolerance", default="", help="Tolerance spec")
    p_g3_log.add_argument(
        "--status",
        choices=["GREEN", "YELLOW", "RED", "PASS", "WARN", "FAIL"],
        default="GREEN",
    )
    p_g3_log.add_argument("--subsystem", default="", help="Subsystem name")
    p_g3_log.add_argument("--kpi", default="", help="Target KPI name")
    p_g3_log.add_argument("--operator", default="", help="Operator name")
    p_g3_log.add_argument("--notes", default="", help="Notes")
    p_g3_log.add_argument("--json", action="store_true", help="Emit JSON output")
    p_g3_log.set_defaults(func=_cmd_gate3)

    p_mat = subparsers.add_parser("matrix", help="Run multi-config matrix, S0-S6b red-team, & T/W-W/S")
    p_mat.add_argument(
        "configs",
        type=Path,
        nargs="+",
        help="One or more YAML aircraft configs or directories containing *.yaml",
    )
    p_mat.add_argument("--mode", choices=["L0", "L1", "L2", "L3"], default="L1")
    p_mat.add_argument("--caliber", choices=["limit", "bom"], default="limit")
    p_mat.add_argument("--redteam", action="store_true", help="Also run S0-S6b red-team scenarios")
    p_mat.add_argument("--constraints", action="store_true", help="Also compute T/W-W/S constraints")
    p_mat.add_argument("--ws-min", type=float, default=30.0)
    p_mat.add_argument("--ws-max", type=float, default=200.0)
    p_mat.add_argument("--bank-angle", type=float, default=45.0)
    p_mat.add_argument("--sg-max", type=float, default=50.0)
    p_mat.add_argument("--json", action="store_true", help="Emit JSON output")
    p_mat.set_defaults(func=_cmd_matrix)
