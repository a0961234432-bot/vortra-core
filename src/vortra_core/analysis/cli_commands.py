"""CLI subcommands for Slice 3 analysis, KOH calibration & L2 Auto-Trim (`mc`, `sensitivity`, `advise`, `pareto`, `koh`, `autotrim`)."""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from pydantic import ValidationError

from vortra_core.analysis.advise import advise
from vortra_core.analysis.autotrim import auto_trim
from vortra_core.analysis.montecarlo import run_monte_carlo
from vortra_core.analysis.pareto import run_pareto_nsga2
from vortra_core.analysis.sensitivity import run_taguchi_sn, run_tornado_sensitivity
from vortra_core.calibration.koh import fit_koh_calibration
from vortra_core.exceptions import PhysicsDomainError, PhysicsValidationError
from vortra_core.physics.solver import solve_batch, solve_single
from vortra_core.schema.aircraft import AircraftSpec
from vortra_core.schema.autotrim import AutoTrimRequest, AutoTrimResult


def _cmd_mc(args: argparse.Namespace) -> int:
    spec = AircraftSpec.from_yaml(args.config)
    summary = run_monte_carlo(
        spec,
        n_samples=args.n_samples,
        seed=args.seed,
        mode=args.mode,
        caliber=args.caliber,
    )
    assert not isinstance(summary, tuple)
    if args.json:
        print(json.dumps(summary.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0

    print(
        f"[Monte Carlo | {summary.config_name} | N={summary.n_samples} | seed={summary.seed} | "
        f"mode={summary.mode} | caliber={summary.caliber} | elapsed={summary.elapsed_s:.3f}s]"
    )
    print(
        f"  Redline pass: {summary.redline_pass_count}/{summary.n_samples} "
        f"({summary.redline_pass_rate * 100:.2f}%, P95={'PASS' if summary.p95_redline_passed else 'FAIL'}) | "
        f"Voltage collapse: {summary.voltage_collapse_count} ({summary.voltage_collapse_rate * 100:.2f}%)"
    )
    for kpi_name in ("t_real_min", "v_stall_ms", "oew_kg", "sf_spar", "sf_skin_90", "i_sag_pk_a"):
        if kpi_name in summary.kpis:
            st = summary.kpis[kpi_name]
            print(
                f"  {kpi_name:12s}: P5={st.p5:.4g} | P50={st.p50:.4g} | P95={st.p95:.4g} | "
                f"mean={st.mean:.4g} (std={st.std:.4g})"
            )
    return 0


def _cmd_sensitivity(args: argparse.Namespace) -> int:
    spec = AircraftSpec.from_yaml(args.config)
    if args.method == "taguchi":
        res = run_taguchi_sn(
            spec,
            array_type=args.array,
            target_kpi=args.kpi,
            sn_type=args.sn_type,
            mode=args.mode,
            caliber=args.caliber,
        )
        if args.json:
            print(json.dumps(res.model_dump(mode="json"), indent=2, ensure_ascii=False))
            return 0
        print(
            f"[Taguchi {res.array_type} | kpi={res.target_kpi} | sn={res.sn_type} | "
            f"ranked={res.ranked_factors}]"
        )
        for fname in res.ranked_factors:
            eff = res.factor_effects[fname]
            print(f"  {fname:16s}: delta_dB={eff['delta_db']:.3f} | best_level={res.best_levels[fname]:.4g}")
        return 0

    tor = run_tornado_sensitivity(
        spec,
        target_kpi=args.kpi,
        rel_delta=args.rel_delta,
        mode=args.mode,
        caliber=args.caliber,
    )
    if args.json:
        print(json.dumps(tor.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0
    print(f"[Tornado | kpi={tor.target_kpi} | base={tor.base_val:.4g}]")
    for b in tor.bars:
        print(
            f"  {b.parameter:22s}: low={b.low_val:.4g} | base={b.base_val:.4g} | "
            f"high={b.high_val:.4g} | swing={b.swing:.4g}"
        )
    return 0


def _cmd_advise(args: argparse.Namespace) -> int:
    spec = AircraftSpec.from_yaml(args.config)
    bundle = solve_single(spec, mode=args.mode, caliber=args.caliber)
    tor = (
        run_tornado_sensitivity(spec, mode=args.mode, caliber=args.caliber)
        if args.with_tornado
        else None
    )
    report = advise(spec, bundle, tornado=tor)
    if args.json:
        print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0
    print(report.summary)
    for it in report.items:
        print(f"  [{it.severity}] {it.id} ({it.kpi_symbol}={it.current_value:.4g}, target {it.target_spec}): {it.message}")
        for act in it.recommended_actions:
            print(f"    - {act}")
    return 0


def _cmd_pareto(args: argparse.Namespace) -> int:
    spec = AircraftSpec.from_yaml(args.config)
    res = run_pareto_nsga2(
        spec,
        pop_size=args.pop_size,
        n_generations=args.generations,
        seed=args.seed,
        mode=args.mode,
        caliber=args.caliber,
    )
    if args.json:
        print(json.dumps(res.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0
    print(
        f"[Pareto NSGA-II | {res.config_name} | status={res.status} | feasible={res.feasible_count}/{res.pop_size} | "
        f"frontier={len(res.frontier)} | bottleneck={res.bottleneck_constraint}]"
    )
    for idx, cand in enumerate(res.frontier[:10], start=1):
        print(
            f"  #{idx}: objs={cand.objectives} | vars={ {k: round(v, 4) for k, v in cand.design_vars.items()} } "
            f"| CV={cand.total_violation:.4g}"
        )
    return 0


def _cmd_koh(args: argparse.Namespace) -> int:
    x_cols = [c.strip() for c in args.x_cols.split(",") if c.strip()]
    if not x_cols:
        raise PhysicsValidationError("--x-cols must specify at least one CSV column")

    x_rows: list[list[float]] = []
    y_rows: list[float] = []
    with Path(args.csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            x_rows.append([float(row[c]) for c in x_cols])
            y_rows.append(float(row[args.y_col]))
    x_exp = np.asarray(x_rows, dtype=np.float64)
    y_exp = np.asarray(y_rows, dtype=np.float64)

    if args.config is not None:
        spec = AircraftSpec.from_yaml(args.config)
        theta_params = [p.strip() for p in args.theta_params.split(",") if p.strip()]
        if not theta_params:
            theta_params = ["eta_tot_scale"]
        bounds: list[tuple[float, float]] = []
        for tp in theta_params:
            if tp == "eta_tot_scale":
                bounds.append((0.70, 1.30))
            elif tp == "cardboard_scale":
                bounds.append((0.60, 1.40))
            elif tp == "f_rough":
                bounds.append((0.60, 1.00))
            elif tp == "cd_misc":
                bounds.append((0.0, 0.02))
            else:
                bounds.append((0.5, 1.5))

        def _eta_physics(x_in: np.ndarray, theta: np.ndarray) -> np.ndarray:
            n_pts = x_in.shape[0]
            ovr: dict[str, np.ndarray] = {
                col: x_in[:, idx] for idx, col in enumerate(x_cols)
            }
            for idx, tp in enumerate(theta_params):
                ovr[tp] = np.full(n_pts, float(theta[idx]), dtype=np.float64)
            out = solve_batch(spec, overrides=ovr, mode=args.mode, caliber=args.caliber, raise_on_collapse=False)
            return np.asarray(out[args.target_kpi], dtype=np.float64)

        _, result = fit_koh_calibration(
            _eta_physics,
            x_exp,
            y_exp,
            theta_bounds=bounds,
            theta_names=theta_params,
        )
    else:
        def _eta_linear(x_in: np.ndarray, theta: np.ndarray) -> np.ndarray:
            return theta[0] * x_in[:, 0] + theta[1]

        y_span = max(float(np.ptp(y_exp)), 1.0)
        _, result = fit_koh_calibration(
            _eta_linear,
            x_exp,
            y_exp,
            theta_bounds=[(-100.0, 100.0), (-10.0 * y_span, 10.0 * y_span)],
            theta_names=["slope", "intercept"],
        )

    if args.json:
        print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0
    print(
        f"[KOH Calibration | n_obs={result.n_obs} | rho={result.rho_scale:.4f} | "
        f"theta={dict(zip(result.theta_names, result.theta_hat, strict=True))} | "
        f"RMSE_model={result.rmse_model_only:.4g} -> RMSE_cal={result.rmse_calibrated:.4g} | R2={result.r2_calibrated:.4f}]"
    )
    return 0


def _write_autotrim_yaml_atomic(spec: AircraftSpec, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data = spec.to_yaml_dict()
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=out_path.parent,
            prefix=".vcore_autotrim_",
            suffix=".yaml",
            delete=False,
        ) as tf:
            tmp_path = Path(tf.name)
            yaml.safe_dump(data, tf, sort_keys=False, allow_unicode=True)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, out_path)
    except Exception:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
        raise


def _cmd_autotrim(args: argparse.Namespace) -> int:
    try:
        if args.out is not None:
            if args.out.resolve() == args.config.resolve() and not args.force:
                print(
                    f"Refusing to overwrite input config '{args.config}' without --force.",
                    file=sys.stderr,
                )
                return 2
            if args.out.exists() and args.out.is_dir():
                print(
                    f"Output path '{args.out}' is a directory; specify a YAML file path.",
                    file=sys.stderr,
                )
                return 2

        spec = AircraftSpec.from_yaml(args.config)
        req = AutoTrimRequest(
            spec=spec,
            caliber=args.caliber,
            locked_vars=list(args.lock or []),
            allow_override_measured=bool(args.allow_override_measured),
            max_evals=args.max_evals,
            timeout_s=args.timeout,
        )
        res: AutoTrimResult = auto_trim(req)
        if args.out is not None and res.status != "solver_diverged":
            _write_autotrim_yaml_atomic(res.spec, args.out)
    except (PhysicsValidationError, PhysicsDomainError, ValidationError, yaml.YAMLError, OSError) as exc:
        print(f"autotrim error: {exc}", file=sys.stderr)
        return 2

    exit_code = 1 if res.status == "solver_diverged" else 0
    if args.json:
        print(json.dumps(res.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return exit_code

    print(
        f"[Auto-Trim | {res.spec.name} | caliber={args.caliber} | "
        f"status={res.status} ({res.reason_code}) | evals={res.evals_used} | elapsed={res.elapsed_s:.3f}s]"
    )
    print(f"  {res.message}")
    for d in res.diffs:
        ovr = " [overrode measured]" if d.overrode_measured else ""
        print(
            f"  {d.field:26s}: {d.before:.6g} -> {d.after:.6g} {d.unit} ({d.delta_pct:+.2f}%){ovr}"
        )
    for idx, bn in enumerate(res.bottlenecks, start=1):
        pair = f"{bn.redline_a} <-> {bn.redline_b}" if bn.redline_b else bn.redline_a
        print(
            f"  Bottleneck #{idx} ({pair}, sev={bn.severity:.3g}, levers={bn.conflicting_levers}): "
            f"{bn.unlock_guidance}"
        )
    if args.out is not None:
        if res.status == "solver_diverged":
            print("  Skipped writing --out because Auto-Trim returned solver_diverged.")
        else:
            print(f"  Wrote trimmed config: {args.out}")
    return exit_code


def register_analysis_subcommands(subparsers: Any) -> None:
    """Attach Slice 3 analysis & KOH subcommands to vcore CLI subparsers."""
    p_mc = subparsers.add_parser("mc", help="Run vectorized Monte Carlo uncertainty analysis")
    p_mc.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_mc.add_argument("--n-samples", type=int, default=5000, help="Number of MC samples")
    p_mc.add_argument("--seed", type=int, default=42, help="PCG64 deterministic seed")
    p_mc.add_argument("--mode", choices=["L0", "L1"], default="L1", help="Physics fidelity mode")
    p_mc.add_argument("--caliber", choices=["limit", "bom"], default="limit", help="Weight caliber")
    p_mc.add_argument("--json", action="store_true", help="Emit JSON summary")
    p_mc.set_defaults(func=_cmd_mc)

    p_sens = subparsers.add_parser("sensitivity", help="Run Tornado or Taguchi S/N sensitivity")
    p_sens.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_sens.add_argument("--method", choices=["tornado", "taguchi"], default="tornado")
    p_sens.add_argument("--array", choices=["L9", "L18"], default="L9", help="Taguchi orthogonal array")
    p_sens.add_argument("--kpi", default="t_real_min", help="Target KPI name")
    p_sens.add_argument(
        "--sn-type",
        choices=["larger_is_better", "smaller_is_better", "nominal_is_best"],
        default="larger_is_better",
    )
    p_sens.add_argument("--rel-delta", type=float, default=0.10, help="Relative Tornado perturbation")
    p_sens.add_argument("--mode", choices=["L0", "L1"], default="L1")
    p_sens.add_argument("--caliber", choices=["limit", "bom"], default="limit")
    p_sens.add_argument("--json", action="store_true", help="Emit JSON report")
    p_sens.set_defaults(func=_cmd_sensitivity)

    p_adv = subparsers.add_parser("advise", help="Run read-only engineering diagnostics and advice")
    p_adv.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_adv.add_argument("--mode", choices=["L0", "L1", "L2", "L3"], default=None)
    p_adv.add_argument("--caliber", choices=["limit", "bom"], default="limit")
    p_adv.add_argument("--with-tornado", action="store_true", help="Attach Tornado sensitivity levers")
    p_adv.add_argument("--json", action="store_true", help="Emit JSON report")
    p_adv.set_defaults(func=_cmd_advise)

    p_par = subparsers.add_parser("pareto", help="Run pure-NumPy NSGA-II multi-objective optimization")
    p_par.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_par.add_argument("--pop-size", type=int, default=40, help="NSGA-II population size")
    p_par.add_argument("--generations", type=int, default=25, help="NSGA-II generations")
    p_par.add_argument("--seed", type=int, default=42, help="Deterministic seed")
    p_par.add_argument("--mode", choices=["L0", "L1"], default="L1")
    p_par.add_argument("--caliber", choices=["limit", "bom"], default="limit")
    p_par.add_argument("--json", action="store_true", help="Emit JSON frontier")
    p_par.set_defaults(func=_cmd_pareto)

    p_koh = subparsers.add_parser("koh", help="Fit scipy-only Kennedy & O'Hagan calibration")
    p_koh.add_argument("csv_path", type=Path, help="CSV file with experimental observations")
    p_koh.add_argument("--x-cols", required=True, help="Comma-separated input feature column names")
    p_koh.add_argument("--y-col", required=True, help="Target experimental observation column name")
    p_koh.add_argument("--config", type=Path, default=None, help="Optional aircraft YAML config")
    p_koh.add_argument("--target-kpi", default="t_real_min", help="KPI to calibrate when --config is set")
    p_koh.add_argument("--theta-params", default="eta_tot_scale", help="Comma-separated calibration params")
    p_koh.add_argument("--mode", choices=["L0", "L1"], default="L1")
    p_koh.add_argument("--caliber", choices=["limit", "bom"], default="limit")
    p_koh.add_argument("--json", action="store_true", help="Emit JSON result")
    p_koh.set_defaults(func=_cmd_koh)

    p_trim = subparsers.add_parser(
        "autotrim",
        help="Run Level 2 6-lever Auto-Trim to satisfy hard redlines",
    )
    p_trim.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_trim.add_argument("--caliber", choices=["limit", "bom"], default="limit", help="Weight caliber")
    p_trim.add_argument(
        "--lock",
        action="extend",
        nargs="+",
        default=[],
        help="Whitelist lever(s) to lock during Auto-Trim",
    )
    p_trim.add_argument(
        "--allow-override-measured",
        action="store_true",
        help="Allow Auto-Trim to modify levers marked provenance='measured'",
    )
    p_trim.add_argument("--max-evals", type=int, default=480, help="Maximum solver evaluations")
    p_trim.add_argument("--timeout", type=float, default=10.0, help="Soft optimization timeout in seconds")
    p_trim.add_argument("--out", type=Path, default=None, help="Output YAML path (atomic write)")
    p_trim.add_argument(
        "--force",
        action="store_true",
        help="Allow --out to overwrite input config YAML",
    )
    p_trim.add_argument("--json", action="store_true", help="Emit AutoTrimResult JSON")
    p_trim.set_defaults(func=_cmd_autotrim)
