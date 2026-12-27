"""Offline environment preflight diagnostics (`vcore doctor`) with lazy imports."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import socket
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Literal

CheckStatus = Literal["OK", "WARN", "FAIL"]

_REQUIRED_PACKAGES: tuple[str, ...] = (
    "numpy",
    "scipy",
    "yaml",
    "openpyxl",
    "pydantic",
    "fastapi",
    "uvicorn",
    "jinja2",
    "vortra_core",
)

_WEB_STATIC_FILES: tuple[str, ...] = ("index.html", "app.js", "styles.css")


def _make_result(
    name: str,
    status: CheckStatus,
    message: str,
    *,
    remediation: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "status": status,
        "message": message,
        "remediation": remediation,
        "details": details or {},
    }


def _check_python_env() -> dict[str, Any]:
    ver_tuple = (sys.version_info.major, sys.version_info.minor)
    ver_str = f"{ver_tuple[0]}.{ver_tuple[1]}.{sys.version_info.micro}"
    if ver_tuple < (3, 13):
        return _make_result(
            "python_env",
            "FAIL",
            f"Python 版本過舊：{ver_str}（需求 >= 3.13）",
            remediation="請安裝 Python 3.13 以上版本，並於 vortra-core 目錄執行 uv sync。",
            details={"python_version": ver_str},
        )

    missing: list[str] = []
    broken: dict[str, str] = {}
    for pkg in _REQUIRED_PACKAGES:
        try:
            importlib.import_module(pkg)
        except ImportError as exc:
            missing.append(pkg)
            broken[pkg] = str(exc)
        except Exception as exc:
            missing.append(pkg)
            broken[pkg] = f"{type(exc).__name__}: {exc}"

    if missing:
        return _make_result(
            "python_env",
            "FAIL",
            f"缺少或無法載入必要套件：{', '.join(missing)}（Python {ver_str}）",
            remediation="請於 vortra-core 目錄執行 `uv sync` 建立或修復離線虛擬環境。",
            details={"python_version": ver_str, "missing": missing, "errors": broken},
        )

    return _make_result(
        "python_env",
        "OK",
        f"Python {ver_str} 與全部 {len(_REQUIRED_PACKAGES)} 個核心相依套件正常。",
        details={"python_version": ver_str, "packages": list(_REQUIRED_PACKAGES)},
    )


def _check_web_assets() -> dict[str, Any]:
    static_dir = Path(__file__).resolve().parent / "web" / "static"
    if not static_dir.is_dir():
        return _make_result(
            "web_assets",
            "FAIL",
            f"找不到前端靜態資源目錄：{static_dir}",
            remediation="請確認 vortra_core/web/static 目錄完整存在，並重新執行 `uv sync`。",
            details={"static_dir": str(static_dir)},
        )

    missing_or_empty: list[str] = []
    sizes: dict[str, int] = {}
    for fname in _WEB_STATIC_FILES:
        fpath = static_dir / fname
        if not fpath.is_file():
            missing_or_empty.append(f"{fname} (遺失)")
            continue
        try:
            sz = fpath.stat().st_size
        except OSError as exc:
            missing_or_empty.append(f"{fname} ({exc})")
            continue
        if sz <= 0:
            missing_or_empty.append(f"{fname} (空檔案)")
        else:
            sizes[fname] = sz

    if missing_or_empty:
        return _make_result(
            "web_assets",
            "FAIL",
            f"前端靜態資源異常：{', '.join(missing_or_empty)}",
            remediation="請確認 index.html、app.js、styles.css 存在且非空檔案。",
            details={"static_dir": str(static_dir), "issues": missing_or_empty},
        )

    return _make_result(
        "web_assets",
        "OK",
        f"離線工作台靜態資源完整（{', '.join(_WEB_STATIC_FILES)}）。",
        details={"static_dir": str(static_dir), "sizes": sizes},
    )


def _check_rag_data() -> dict[str, Any]:
    try:
        from vortra_core.rag.registry import load_mrowczynski_2024, load_raymer_fig16_14

        mrow = load_mrowczynski_2024()
        raymer = load_raymer_fig16_14()
    except Exception as exc:
        return _make_result(
            "rag_data",
            "FAIL",
            f"無法載入內建 RAG 文獻查表資料（{type(exc).__name__}: {exc}）",
            remediation="請確認 src/vortra_core/rag/data/*.json 存在且格式有效。",
            details={"error": str(exc)},
        )

    if not mrow or not raymer:
        return _make_result(
            "rag_data",
            "FAIL",
            "RAG 文獻查表資料為空。",
            remediation="請檢查 src/vortra_core/rag/data/ 內 JSON 查表檔是否完整。",
        )

    return _make_result(
        "rag_data",
        "OK",
        "RAG 文獻查表資料（Mrowczynski 2024 / Raymer Fig.16-14）載入正常。",
        details={"mrowczynski_keys": len(mrow), "raymer_keys": len(raymer)},
    )


def _resolve_config_in_dir(configs_dir: Path, requested: str) -> tuple[Path | None, list[str], str | None]:
    req = requested.strip()
    if not req:
        return None, [], "指定的 --config 名稱為空。"
    if ".." in req or "/" in req or "\\" in req:
        return None, [], f"不合法的組態檔名 '{requested}'（禁止包含路徑分隔或 '..'）。"

    found = (
        sorted(
            p for p in configs_dir.iterdir() if p.is_file() and p.suffix.lower() in (".yaml", ".yml")
        )
        if configs_dir.is_dir()
        else []
    )
    names = [p.name for p in found]
    by_name = {p.name: p for p in found}
    if req in by_name:
        return by_name[req], names, None
    for ext in (".yaml", ".yml"):
        cand = f"{req}{ext}"
        if cand in by_name:
            return by_name[cand], names, None
    return None, names, None


def _check_data_dir(data_dir: Path | None, config: str | None) -> dict[str, Any]:
    effective_dir = data_dir
    if effective_dir is None:
        env_dir = os.environ.get("VORTRA_DATA_DIR")
        if env_dir:
            effective_dir = Path(env_dir)

    if effective_dir is None:
        if config:
            return _make_result(
                "data_dir",
                "FAIL",
                f"已指定 --config '{config}'，但未設定 --data-dir 或 VORTRA_DATA_DIR。",
                remediation="請搭配 --data-dir <資料目錄> 使用，或移除 --config 以合成範例機模式啟動。",
                details={"config": config},
            )
        return _make_result(
            "data_dir",
            "OK",
            "未指定資料目錄，將以內建合成範例機模式（Synthetic Sample）啟動。",
            details={"mode": "synthetic_sample"},
        )

    if not effective_dir.exists() or not effective_dir.is_dir():
        return _make_result(
            "data_dir",
            "FAIL",
            f"資料目錄不存在或非資料夾：{effective_dir}",
            remediation="請檢查 --data-dir 或 VORTRA_DATA_DIR 路徑是否正確，或改以無參數模式啟動。",
            details={"data_dir": str(effective_dir)},
        )

    # Check writability for gate3_logs.jsonl parent directory (and existing log file if present)
    try:
        gate3_file = effective_dir / "gate3_logs.jsonl"
        if gate3_file.exists() and not os.access(gate3_file, os.W_OK):
            raise PermissionError(f"gate3_logs.jsonl 無法寫入：{gate3_file}")
        with tempfile.NamedTemporaryFile(
            dir=effective_dir, prefix=".vcore_doctor_", delete=True
        ) as probe:
            probe.write(b"ok")
            probe.flush()
    except Exception as exc:
        return _make_result(
            "data_dir",
            "FAIL",
            f"資料目錄無寫入權限（Gate 3 日誌無法寫入）：{effective_dir}（{exc}）",
            remediation="請確認資料目錄與 gate3_logs.jsonl 具備寫入權限，且未被防毒或唯讀鎖定。",
            details={"data_dir": str(effective_dir), "error": str(exc)},
        )

    configs_dir = effective_dir / "configs"
    found = (
        sorted(
            p for p in configs_dir.iterdir() if p.is_file() and p.suffix.lower() in (".yaml", ".yml")
        )
        if configs_dir.is_dir()
        else []
    )
    config_names = [p.name for p in found]

    if config is not None:
        target, names, err_msg = _resolve_config_in_dir(configs_dir, config)
        if err_msg is not None:
            return _make_result(
                "data_dir",
                "FAIL",
                err_msg,
                remediation="請只輸入 configs/ 目錄內的檔名或前綴（例如 a4 或 a4.yaml）。",
                details={"data_dir": str(effective_dir), "available_configs": names},
            )
        if target is None:
            avail = ", ".join(names) if names else "（無可用 .yaml 檔）"
            return _make_result(
                "data_dir",
                "FAIL",
                f"找不到指定組態檔 '{config}'（搜尋目錄：{configs_dir}）。",
                remediation=f"請確認檔名是否正確。目前可用組態：{avail}",
                details={"data_dir": str(effective_dir), "configs_dir": str(configs_dir), "available_configs": names},
            )

        try:
            from vortra_core.schema.aircraft import AircraftSpec

            spec = AircraftSpec.from_yaml(target)
        except Exception as exc:
            return _make_result(
                "data_dir",
                "FAIL",
                f"組態檔 '{target.name}' 驗證失敗：{exc}",
                remediation="請檢查 YAML 欄位格式、數值有限性與跨欄位物理限制（如 V_cutoff < V_nom、v_cruise > v_stall_req、oew_max <= mtow_limit）。",
                details={"data_dir": str(effective_dir), "config_path": str(target), "error": str(exc)},
            )

        return _make_result(
            "data_dir",
            "OK",
            f"資料目錄可寫，且組態 '{target.name}'（{spec.name}）驗證通過（共 {len(config_names)} 份 YAML）。",
            details={
                "data_dir": str(effective_dir),
                "resolved_config": target.name,
                "spec_name": spec.name,
                "available_configs": config_names,
            },
        )

    if not config_names:
        return _make_result(
            "data_dir",
            "WARN",
            f"資料目錄可寫，但 configs/ 目錄下尚未發現 .yaml 組態檔：{configs_dir}",
            remediation="可將 .yaml 放入 configs/ 目錄，或於工作台直接點擊「載入範例機」或拖放匯入 YAML。",
            details={"data_dir": str(effective_dir), "available_configs": []},
        )

    return _make_result(
        "data_dir",
        "OK",
        f"資料目錄可寫，偵測到 {len(config_names)} 份組態檔（{', '.join(config_names)}）。",
        details={"data_dir": str(effective_dir), "available_configs": config_names},
    )


def _probe_health_fallback(host: str, port: int, timeout: float = 0.5) -> dict[str, Any] | None:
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


def _is_port_free_fallback(host: str, port: int) -> bool:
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


def _check_port(port: int, host: str = "127.0.0.1") -> dict[str, Any]:
    if not (1 <= port <= 65535):
        return _make_result(
            "port",
            "FAIL",
            f"無效的埠號：{port}（必須介於 1–65535）",
            remediation="請指定合法埠號（預設為 8765）。",
            details={"host": host, "port": port},
        )

    try:
        from vortra_core.bridges.cli_commands import _is_port_free, _probe_vortra_health

        probe_fn = _probe_vortra_health
        free_fn = _is_port_free
    except Exception:
        probe_fn = _probe_health_fallback
        free_fn = _is_port_free_fallback

    existing = probe_fn(host, port)
    if existing is not None:
        return _make_result(
            "port",
            "OK",
            f"{host}:{port} 已有執行中的 Vortra 工作台（data_dir={existing.get('data_dir')}），啟動時將自動重用。",
            details={"host": host, "port": port, "state": "reusable", "health": existing},
        )

    if free_fn(host, port):
        return _make_result(
            "port",
            "OK",
            f"本機埠號 {host}:{port} 可供工作台綁定使用。",
            details={"host": host, "port": port, "state": "free"},
        )

    return _make_result(
        "port",
        "WARN",
        f"本機埠號 {host}:{port} 已被其他程式佔用；啟動工作台時將自動切換至下一個可用埠號。",
        remediation="若需固定使用此埠號，請先關閉佔用該埠的程式或改用 `--port <新埠號>`。",
        details={"host": host, "port": port, "state": "occupied_will_fallback"},
    )


def _check_schema_v12() -> dict[str, Any]:
    try:
        from typing import get_args

        from vortra_core.exceptions import PhysicsValidationError
        from vortra_core.physics.solver import _PROVENANCE_TAINT_WEIGHT
        from vortra_core.schema.aircraft import AircraftSpec, ProvenanceTier, WingSpec

        tier_args = set(get_args(ProvenanceTier))
        if "auto-sized" not in tier_args:
            return _make_result(
                "schema_v12",
                "FAIL",
                "ProvenanceTier 缺少 'auto-sized' 層級定義。",
                remediation="請確認 schema/aircraft.py 已升級至 v1.2.0。",
            )
        if _PROVENANCE_TAINT_WEIGHT.get("auto-sized") != 0.75:
            return _make_result(
                "schema_v12",
                "FAIL",
                f"_PROVENANCE_TAINT_WEIGHT['auto-sized'] 權重異常：{_PROVENANCE_TAINT_WEIGHT.get('auto-sized')}",
                remediation="請確認 physics/solver.py 已設定 'auto-sized' 權重為 0.75。",
            )

        spec = AircraftSpec(
            wing=WingSpec(span_m=1.8, aspect_ratio=6.0),
            extensions={"vortra_doctor": {"probe": True}},
            provenance={"wing.span_m": "auto-sized"},
        )
        if spec.schema_version != "1.2" or spec.extensions != {"vortra_doctor": {"probe": True}}:
            return _make_result(
                "schema_v12",
                "FAIL",
                f"AircraftSpec v1.2 預設欄位或 extensions 驗證異常（schema_version={spec.schema_version!r}）。",
                remediation="請檢查 schema/aircraft.py 的 schema_version 與 extensions 定義。",
            )

        rejected = False
        try:
            AircraftSpec(
                wing=WingSpec(span_m=1.8, aspect_ratio=6.0),
                extensions={"bad key!": {"x": 1}},
            )
        except PhysicsValidationError:
            rejected = True
        if not rejected:
            return _make_result(
                "schema_v12",
                "FAIL",
                "AircraftSpec.extensions 未正確攔截不合法的 namespace key。",
                remediation="請檢查 schema/aircraft.py 的 _validate_extensions 驗證規則。",
            )
    except Exception as exc:
        return _make_result(
            "schema_v12",
            "FAIL",
            f"Schema v1.2 檢查失敗（{type(exc).__name__}: {exc}）",
            remediation="請檢查 vortra_core/schema/aircraft.py 與 physics/solver.py。",
            details={"error": str(exc)},
        )

    return _make_result(
        "schema_v12",
        "OK",
        "Schema v1.2（schema_version、extensions 無損驗證與 auto-sized 溯源層級）檢查通過。",
        details={
            "supported_schema_versions": ["1.1", "1.2"],
            "auto_sized_weight": 0.75,
        },
    )


def _check_autotrim_smoke() -> dict[str, Any]:
    try:
        import math

        from vortra_core.analysis.autotrim import auto_trim
        from vortra_core.schema.autotrim import AutoTrimRequest, AutoTrimResult
        from vortra_core.web.app import build_generic_sample_spec

        sample_spec = build_generic_sample_spec()
        res = auto_trim(AutoTrimRequest(spec=sample_spec, max_evals=12, timeout_s=2.0))

        if not isinstance(res, AutoTrimResult):
            return _make_result(
                "autotrim_smoke",
                "FAIL",
                f"Auto-Trim 冒煙測試回傳型別異常：{type(res).__name__}",
                remediation="請檢查 vortra_core/analysis/autotrim.py 的 auto_trim 實作。",
            )
        if res.status not in ("exact", "approximate", "solver_diverged"):
            return _make_result(
                "autotrim_smoke",
                "FAIL",
                f"Auto-Trim 冒煙測試回傳未知 status：{res.status!r}",
                remediation="請檢查 AutoTrimResult.status 輸出契約。",
            )
        if res.evals_used < 1 or not math.isfinite(res.elapsed_s) or res.elapsed_s < 0.0:
            return _make_result(
                "autotrim_smoke",
                "FAIL",
                f"Auto-Trim 冒煙測試指標異常（evals_used={res.evals_used}, elapsed_s={res.elapsed_s}）。",
                remediation="請檢查 auto_trim 的評估計數與計時邏輯。",
            )
        for d in res.diffs:
            if not (
                math.isfinite(d.before)
                and math.isfinite(d.after)
                and math.isfinite(d.delta_pct)
            ):
                return _make_result(
                    "autotrim_smoke",
                    "FAIL",
                    f"Auto-Trim 冒煙測試 diff 含非有限數值：{d.field}",
                    remediation="請檢查 auto_trim 的數值清理邏輯。",
                )
        for b in res.bottlenecks:
            if not math.isfinite(b.severity):
                return _make_result(
                    "autotrim_smoke",
                    "FAIL",
                    f"Auto-Trim 冒煙測試 bottleneck severity 含非有限數值：{b.redline_a}",
                    remediation="請檢查 auto_trim 的瓶頸歸因計算。",
                )
    except Exception as exc:
        return _make_result(
            "autotrim_smoke",
            "FAIL",
            f"L2 Auto-Trim 冒煙檢查失敗（{type(exc).__name__}: {exc}）",
            remediation="請檢查 vortra_core/analysis/autotrim.py 與相依求解器模組。",
            details={"error": str(exc)},
        )

    return _make_result(
        "autotrim_smoke",
        "OK",
        f"L2 Auto-Trim 冒煙檢查通過（status={res.status}, reason={res.reason_code}, evals_used={res.evals_used}）。",
        details={
            "status": res.status,
            "reason_code": res.reason_code,
            "evals_used": res.evals_used,
            "elapsed_s": res.elapsed_s,
        },
    )


def run_doctor(
    *,
    data_dir: Path | None = None,
    config: str | None = None,
    port: int = 8765,
    host: str = "127.0.0.1",
) -> dict[str, Any]:
    """Run all offline preflight diagnostics without raising uncaught exceptions."""
    checks = [
        _check_python_env(),
        _check_web_assets(),
        _check_rag_data(),
        _check_schema_v12(),
        _check_autotrim_smoke(),
        _check_data_dir(data_dir, config),
        _check_port(port, host=host),
    ]
    has_fail = any(c["status"] == "FAIL" for c in checks)
    has_warn = any(c["status"] == "WARN" for c in checks)
    return {
        "ok": not has_fail,
        "has_fail": has_fail,
        "has_warn": has_warn,
        "checks": checks,
    }


def format_doctor_text(report: dict[str, Any]) -> str:
    """Format doctor diagnostics into human-readable zh-TW text with ASCII status tags."""
    lines = ["[Vortra-Core 離線環境預檢 (vcore doctor)]"]
    for chk in report.get("checks", []):
        tag = chk.get("status", "FAIL")
        name = chk.get("name", "unknown")
        msg = chk.get("message", "")
        lines.append(f"[{tag}] {name}: {msg}")
        rem = chk.get("remediation")
        if rem:
            lines.append(f"       -> 建議處理：{rem}")
    if report.get("has_fail"):
        lines.append("結果：預檢未通過（存在 [FAIL] 項目），請依上述建議修正後再啟動工作台。")
    elif report.get("has_warn"):
        lines.append("結果：預檢通過（含 [WARN] 提示，可正常啟動工作台）。")
    else:
        lines.append("結果：全部檢查通過（[OK]），可正常啟動工作台。")
    return "\n".join(lines)


def _cmd_doctor(args: argparse.Namespace) -> int:
    try:
        report = run_doctor(
            data_dir=args.data_dir,
            config=args.config,
            port=args.port,
        )
    except Exception as exc:
        report = {
            "ok": False,
            "has_fail": True,
            "has_warn": False,
            "checks": [
                _make_result(
                    "doctor_internal",
                    "FAIL",
                    f"預檢執行時發生非預期錯誤（{type(exc).__name__}: {exc}）",
                    remediation="請檢查 Python 虛擬環境與參數設定。",
                )
            ],
        }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_doctor_text(report))
    return 0 if report.get("ok") else 1


def register_doctor_subcommand(subparsers: Any) -> None:
    """Attach the `doctor` preflight diagnostic subcommand."""
    p_doc = subparsers.add_parser(
        "doctor",
        help="Run offline preflight diagnostics (Python env, web assets, RAG, data_dir/YAML, port)",
    )
    p_doc.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Optional data directory containing configs/ and gate3_logs.jsonl",
    )
    p_doc.add_argument(
        "--config",
        default=None,
        help="Optional YAML config filename or stem inside <data-dir>/configs/ to validate",
    )
    p_doc.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Target local workbench port to probe (default 8765)",
    )
    p_doc.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON diagnostic report",
    )
    p_doc.set_defaults(func=_cmd_doctor)
