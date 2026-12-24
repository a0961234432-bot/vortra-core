"""CLI subcommands for Slice 4: export, import-gate3, and serve."""

from __future__ import annotations

import argparse
import json
import os
import socket
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from vortra_core.analysis.matrix import compare_configs
from vortra_core.analysis.montecarlo import MonteCarloSummary, run_monte_carlo
from vortra_core.bridges.export_html import export_html
from vortra_core.bridges.export_param import export_param
from vortra_core.bridges.export_tex import export_tex
from vortra_core.bridges.export_vspscript import export_vspscript
from vortra_core.bridges.export_xlsx import export_xlsx
from vortra_core.bridges.import_gate3 import import_gate3
from vortra_core.calibration.store import CalibrationStore
from vortra_core.physics.solver import solve_single
from vortra_core.schema.aircraft import AircraftSpec, FidelityLevel


def _resolve_export_paths(
    config_path: Path,
    fmt: str,
    out: Path | None,
) -> dict[str, Path]:
    all_formats = ("xlsx", "html", "tex", "param", "vspscript")
    if fmt != "all":
        if out is None:
            return {fmt: Path(f"{config_path.stem}.{fmt}")}
        if out.exists() and out.is_dir():
            return {fmt: out / f"{config_path.stem}.{fmt}"}
        return {fmt: out}

    if out is None:
        out_dir = Path(".")
        stem = config_path.stem
    elif out.suffix:
        out_dir = out.parent
        stem = out.stem
    else:
        out_dir = out
        stem = config_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    return {f: out_dir / f"{stem}.{f}" for f in all_formats}


def _cmd_export(args: argparse.Namespace) -> int:
    spec = AircraftSpec.from_yaml(args.config)
    mode: FidelityLevel | None = args.mode
    caliber = args.caliber
    targets = _resolve_export_paths(args.config, args.format, args.out)

    bundle = solve_single(spec, mode=mode, caliber=caliber)
    mat_specs: list[AircraftSpec | Path] = [spec]
    if args.configs:
        mat_specs.extend(args.configs)
    mat_mode: FidelityLevel | None = mode or "L1"
    matrix = compare_configs(mat_specs, mode=mat_mode, caliber=caliber)

    mc_summary: MonteCarloSummary | None = None
    mc_samples = None
    if any(f in targets for f in ("xlsx", "html", "tex")):
        mc_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
        mc_summary, mc_samples = run_monte_carlo(
            spec,
            n_samples=args.mc_samples,
            seed=42,
            mode=mc_mode,
            caliber=caliber,
            return_samples=True,
        )  # type: ignore[misc]

    gate3_entries = None
    if args.gate3_log is not None:
        store = CalibrationStore(args.gate3_log)
        gate3_entries = store.list_entries(config_id=spec.name) or store.list_entries()

    written: dict[str, str] = {}
    if "xlsx" in targets:
        p = export_xlsx(
            spec,
            targets["xlsx"],
            bundle=bundle,
            matrix=matrix,
            mc_summary=mc_summary,
            gate3_entries=gate3_entries,
            mode=mode,
            caliber=caliber,
        )
        written["xlsx"] = str(p)
    if "html" in targets:
        export_html(
            spec,
            targets["html"],
            bundle=bundle,
            matrix=matrix,
            mc_summary=mc_summary,
            mc_samples=mc_samples,
            mode=mode,
            caliber=caliber,
        )
        written["html"] = str(targets["html"])
    if "tex" in targets:
        export_tex(
            spec,
            targets["tex"],
            bundle=bundle,
            matrix=matrix,
            mc_summary=mc_summary,
            mode=mode,
            caliber=caliber,
        )
        written["tex"] = str(targets["tex"])
    if "param" in targets:
        export_param(spec, targets["param"], bundle=bundle, mode=mode, caliber=caliber)
        written["param"] = str(targets["param"])
    if "vspscript" in targets:
        export_vspscript(spec, targets["vspscript"], bundle=bundle, mode=mode, caliber=caliber)
        written["vspscript"] = str(targets["vspscript"])

    if args.json:
        print(json.dumps(written, indent=2, ensure_ascii=False))
    else:
        for k, v in written.items():
            print(f"{k}: {v}")
    return 0


def _cmd_import_gate3(args: argparse.Namespace) -> int:
    store = CalibrationStore(args.store) if args.store is not None else None
    entries = import_gate3(
        args.xlsx_path,
        store=store,
        default_config_id=args.config_id,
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
        dest_msg = f" -> appended to {args.store}" if args.store else ""
        print(f"Imported {len(entries)} Gate 3 entries from {args.xlsx_path}{dest_msg}")
        for e in entries:
            print(
                f"  [{e.id}] {e.config_id} | {e.kpi or '-'} | pred={e.predicted:.4g} "
                f"meas={e.measured:.4g} {e.unit} | k_cal={e.k_cal:.4f} | {e.status}"
            )
    return 0


def _probe_vortra_health(host: str, port: int, timeout: float = 0.5) -> dict[str, Any] | None:
    """Return health payload if an active vortra-core workbench responds on host:port."""
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("status") == "ok" and data.get("offline") is True:
                return data
    except Exception:
        return None
    return None


def _is_port_free(host: str, port: int) -> bool:
    """Check whether host:port has no active listener and can be bound cleanly."""
    try:
        with socket.create_connection((host, port), timeout=0.15):
            return False
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((host, port))
            return True
    except OSError:
        return False


def _resolve_serve_port(
    host: str,
    preferred_port: int,
    max_scan: int = 32,
) -> tuple[int, dict[str, Any] | None]:
    """Reuse an existing Vortra instance on preferred_port, or pick the next free port."""
    existing = _probe_vortra_health(host, preferred_port)
    if existing is not None:
        return preferred_port, existing
    if _is_port_free(host, preferred_port):
        return preferred_port, None
    for port in range(preferred_port + 1, preferred_port + max_scan + 1):
        if _is_port_free(host, port):
            return port, None
    raise RuntimeError(
        f"No free port available on {host} in range {preferred_port}..{preferred_port + max_scan}"
    )


def _open_browser_when_ready(host: str, port: int, url: str, timeout_s: float = 15.0) -> threading.Thread:
    """Poll /api/health on a daemon thread and open url in default browser once ready."""

    def _wait_and_open() -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if _probe_vortra_health(host, port, timeout=0.3) is not None:
                webbrowser.open(url)
                return
            time.sleep(0.15)

    t = threading.Thread(target=_wait_and_open, daemon=True)
    t.start()
    return t


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from vortra_core.web.app import create_app

    data_dir = args.data_dir
    if data_dir is None:
        env_dir = os.environ.get("VORTRA_DATA_DIR")
        if env_dir:
            data_dir = Path(env_dir)

    chosen_port, existing_health = _resolve_serve_port(args.host, args.port)
    url = f"http://{args.host}:{chosen_port}/?lang={args.lang}"

    if existing_health is not None:
        running_dir = existing_health.get("data_dir")
        print(f"Vortra Workbench is already running at http://{args.host}:{chosen_port}/ (data_dir={running_dir})")
        if data_dir is not None and running_dir:
            try:
                if Path(str(running_dir)).resolve() != data_dir.resolve():
                    print(f"Warning: running instance uses data_dir={running_dir}, requested={data_dir}")
            except OSError:
                pass
        if args.open:
            webbrowser.open(url)
        return 0

    if chosen_port != args.port:
        print(f"Port {args.port} is occupied by another service; auto-switched to {chosen_port}.")

    app = create_app(data_dir=data_dir, default_config=args.config, default_lang=args.lang)
    if args.open:
        _open_browser_when_ready(args.host, chosen_port, url)
    print(f"Starting Vortra Offline Workbench at http://{args.host}:{chosen_port}/ (Press Ctrl+C to stop)")
    uvicorn.run(app, host=args.host, port=chosen_port, log_level="info")
    return 0


def register_bridge_subcommands(subparsers: Any) -> None:
    """Attach export, import-gate3, and serve CLI subcommands."""
    p_exp = subparsers.add_parser("export", help="Export audit artifacts (.xlsx/.html/.tex/.param/.vspscript)")
    p_exp.add_argument("config", type=Path, help="Path to aircraft YAML config")
    p_exp.add_argument(
        "--format",
        choices=["xlsx", "html", "tex", "param", "vspscript", "all"],
        required=True,
        help="Target export format or 'all'",
    )
    p_exp.add_argument("--out", type=Path, default=None, help="Output file or directory")
    p_exp.add_argument("--mode", choices=["L0", "L1", "L2", "L3"], default=None)
    p_exp.add_argument("--caliber", choices=["limit", "bom"], default="limit")
    p_exp.add_argument("--mc-samples", type=int, default=500, help="MC sample count for xlsx/html/tex")
    p_exp.add_argument("--gate3-log", type=Path, default=None, help="Optional gate3_logs.jsonl to embed")
    p_exp.add_argument("--configs", type=Path, nargs="*", default=None, help="Extra configs for matrix sheet")
    p_exp.add_argument("--json", action="store_true", help="Emit JSON path summary")
    p_exp.set_defaults(func=_cmd_export)

    p_imp = subparsers.add_parser("import-gate3", help="Import Gate3_Exchange table from .xlsx")
    p_imp.add_argument("xlsx_path", type=Path, help="Path to .xlsx workbook")
    p_imp.add_argument("--store", type=Path, default=None, help="Optional gate3_logs.jsonl store to append to")
    p_imp.add_argument("--config-id", default=None, help="Fallback config_id if blank in sheet")
    p_imp.add_argument("--json", action="store_true", help="Emit JSON records")
    p_imp.set_defaults(func=_cmd_import_gate3)

    p_srv = subparsers.add_parser("serve", help="Launch offline local FastAPI web workbench")
    p_srv.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_srv.add_argument("--port", type=int, default=8765, help="Bind port (default 8765)")
    p_srv.add_argument("--data-dir", type=Path, default=None, help="Optional data directory for gate3 logs/configs")
    p_srv.add_argument("--config", default=None, help="Default YAML config filename inside <data-dir>/configs/")
    p_srv.add_argument("--lang", choices=["zh-TW", "en"], default="zh-TW", help="Default UI language (default zh-TW)")
    p_srv.add_argument("--open", action="store_true", help="Auto-open workbench in default browser once ready")
    p_srv.set_defaults(func=_cmd_serve)
