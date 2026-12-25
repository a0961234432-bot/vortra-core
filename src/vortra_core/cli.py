"""vcore CLI entrypoint with extensible subparser registration hook."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path
from typing import Any


def _format_solve_summary(bundle: Any) -> str:
    lines = [
        f"[{bundle.config_name} | caliber={bundle.caliber} ({bundle.mass.w_act_kg:.4f} kg) | modes={bundle.fidelity_map}]",
        f"  OEW={bundle.mass.oew_kg:.4f} kg | MTOW_des={bundle.mass.mtow_des_kg:.4f} kg | CG_C1={bundle.mass.cg_c1_mm:.2f} mm | CG_C3={bundle.mass.cg_c3_mm:.2f} mm",
        f"  Vs={bundle.aerodynamics.v_stall_ms:.4f} m/s | Vs_S2={bundle.aerodynamics.v_stall_s2_ms:.4f} m/s | CD0={bundle.aerodynamics.cd0:.5f} | e={bundle.aerodynamics.oswald_e:.4f} | L/D={bundle.aerodynamics.l_over_d:.4f}",
        f"  SM_C1={bundle.stability.sm_c1*100:.2f}% | SM_C3={bundle.stability.sm_c3*100:.2f}% | Cn_beta={bundle.stability.c_n_beta:.4f} | Cmq={bundle.stability.c_mq:.3f}",
        f"  Pel={bundle.propulsion.p_el_cruise_w:.2f} W | I_cr={bundle.propulsion.i_cruise_a:.2f} A | I_sag={bundle.propulsion.i_sag_pk_a:.2f} A | t_real={bundle.propulsion.t_real_min:.2f} min",
        f"  SF_spar={bundle.structures.sf_spar:.3f} | SF_buck={bundle.structures.sf_buck:.3f} | theta_boom={bundle.structures.theta_boom_deg:.3f} deg | SF_skin80={bundle.structures.sf_skin_80:.3f} | SF_skin90={bundle.structures.sf_skin_90:.3f}",
        f"  Hard Redlines: {'PASS' if bundle.redlines.hard_passed else 'OPEN WARNS/FAILS'} | WARNs={bundle.redlines.open_warns} | FAILs={bundle.redlines.open_fails}",
    ]
    return "\n".join(lines)


def _cmd_migrate_v10(args: argparse.Namespace) -> int:
    from vortra_core.bridges.migrate_v10 import migrate_v10

    outputs = migrate_v10(args.xlsx_path, args.out_dir)
    for k, p in outputs.items():
        print(f"{k}: {p}")
    return 0


def _cmd_solve(args: argparse.Namespace) -> int:
    from vortra_core.physics.solver import solve
    from vortra_core.schema.aircraft import AircraftSpec, CaliberMode, FidelityLevel
    from vortra_core.schema.results import DualCaliberBundle

    spec = AircraftSpec.from_yaml(args.config)
    mode: FidelityLevel | None = args.mode
    caliber: CaliberMode | None = args.caliber
    res = solve(spec, mode=mode, caliber=caliber)
    if args.json:
        print(json.dumps(res.model_dump(mode="json"), indent=2, ensure_ascii=False))
    elif isinstance(res, DualCaliberBundle):
        print(_format_solve_summary(res.limit))
        print("")
        print(_format_solve_summary(res.bom))
    else:
        print(_format_solve_summary(res))
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    from vortra_core.physics.solver import render_delta_audit_markdown
    from vortra_core.schema.aircraft import AircraftSpec

    spec = AircraftSpec.from_yaml(args.config)
    md = render_delta_audit_markdown(spec, out_path=args.out, caliber=args.caliber)
    if args.out:
        print(f"Wrote delta audit report: {args.out}")
    else:
        print(md)
    return 0


def register_subcommands(subparsers: Any) -> None:
    """Extension hook for Slices 2-4 and preflight doctor subcommands."""
    from vortra_core.doctor import register_doctor_subcommand

    register_doctor_subcommand(subparsers)

    try:
        from vortra_core.calibration.cli_commands import register_calibration_subcommands

        register_calibration_subcommands(subparsers)
    except ImportError:
        pass

    try:
        from vortra_core.analysis.cli_commands import register_analysis_subcommands

        register_analysis_subcommands(subparsers)
    except ImportError:
        pass

    try:
        from vortra_core.bridges.cli_commands import register_bridge_subcommands

        register_bridge_subcommands(subparsers)
    except ImportError:
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vcore", description="vortra-core multi-fidelity UAV CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_mig = subparsers.add_parser("migrate-v10", help="Migrate legacy v10 workbook to YAML/BOM/Golden JSON")
    p_mig.add_argument("xlsx_path", type=Path, help="Path to source .xlsx workbook")
    p_mig.add_argument("--out-dir", type=Path, required=True, help="Target private data directory")
    p_mig.set_defaults(func=_cmd_migrate_v10)

    p_sol = subparsers.add_parser("solve", help="Solve an aircraft YAML config")
    p_sol.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_sol.add_argument("--mode", choices=["L0", "L1", "L2", "L3"], default=None, help="Override fidelity mode")
    p_sol.add_argument("--caliber", choices=["limit", "bom", "both"], default=None, help="Weight caliber mode")
    p_sol.add_argument("--json", action="store_true", help="Emit SolveBundle JSON")
    p_sol.set_defaults(func=_cmd_solve)

    p_aud = subparsers.add_parser("audit", help="Generate L0 vs L1 delta_audit.md report")
    p_aud.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_aud.add_argument("--out", type=Path, default=None, help="Output markdown path")
    p_aud.add_argument("--caliber", choices=["limit", "bom"], default="limit", help="Caliber to audit")
    p_aud.set_defaults(func=_cmd_audit)

    register_subcommands(subparsers)
    return parser


def _ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr to UTF-8 so zh-TW CLI output never crashes on cp1252 Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            with contextlib.suppress(Exception):
                reconf(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
