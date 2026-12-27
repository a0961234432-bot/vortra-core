"""Offline local FastAPI workbench bound to 127.0.0.1 with zero external network assets."""

from __future__ import annotations

import asyncio
import json
import math
import re
import tempfile
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, ValidationError

from vortra_core import __version__
from vortra_core.analysis.advise import advise
from vortra_core.analysis.autotrim import auto_trim
from vortra_core.analysis.matrix import (
    compare_configs,
    compute_tw_ws_constraints,
    run_redteam_scenarios,
)
from vortra_core.analysis.montecarlo import MonteCarloSummary, run_monte_carlo
from vortra_core.analysis.pareto import run_pareto_nsga2
from vortra_core.analysis.sensitivity import run_taguchi_sn, run_tornado_sensitivity
from vortra_core.bridges.export_html import export_html
from vortra_core.bridges.export_param import export_param
from vortra_core.bridges.export_tex import export_tex
from vortra_core.bridges.export_vspscript import export_vspscript
from vortra_core.bridges.export_xlsx import export_xlsx
from vortra_core.calibration.store import CalibrationStore, Gate3Status
from vortra_core.exceptions import (
    AppendOnlyViolationError,
    MissingFidelityDataError,
    PhysicsDomainError,
    PhysicsValidationError,
    VortraCoreError,
)
from vortra_core.physics.solver import solve, solve_single
from vortra_core.rag.presets import get_presets_payload
from vortra_core.schema.aircraft import (
    AircraftSpec,
    AirfoilSpec,
    BatterySpec,
    BomItem,
    CaliberMode,
    CardboardSpec,
    FidelityConfig,
    FidelityLevel,
    FlapSpec,
    FuselageSpec,
    GearSpec,
    JointsSpec,
    MissionRequirements,
    PropulsionSpec,
    StructureSpec,
    TailSpec,
    WingSpec,
)
from vortra_core.schema.autotrim import AutoTrimRequest
from vortra_core.schema.results import DualCaliberBundle, SolveBundle

_STATIC_DIR = Path(__file__).resolve().parent / "static"

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'"
)


def build_generic_sample_spec() -> AircraftSpec:
    """Return a strictly synthetic generic textbook UAV spec (zero private project data)."""
    return AircraftSpec(
        name="generic_trainer_180",
        description="Synthetic 1.8m textbook fixed-wing UAV for offline workbench evaluation",
        mission=MissionRequirements(
            v_stall_req_ms=12.0,
            v_cruise_ms=18.0,
            v_dive_ratio=1.4,
            oew_max_kg=4.0,
            mtow_limit_kg=6.0,
            endurance_req_min=30.0,
            roc_target_ms=3.0,
            caliber_mode="limit",
            payload_kg=1.5,
            payload_x_m=0.42,
            temperature_c=25.0,
            altitude_m=0.0,
            relative_humidity_pct=55.0,
        ),
        wing=WingSpec(
            span_m=1.80,
            aspect_ratio=6.0,
            taper_ratio=0.70,
            sweep_qc_deg=0.0,
            ht_ratio=0.76,
            eff_mask_m=0.14,
            delta_alpha_nl_deg=2.0,
            rib_spacing_m=0.15,
            x_spar_m=0.40,
            y_batt_m=0.0,
            wing_mass_override_kg=0.55,
        ),
        airfoil=AirfoilSpec(
            name="NACA 2412",
            thickness_ratio=0.12,
            max_thickness_xc=0.30,
            cl_max_2d=1.45,
            cm0=-0.05,
            alpha_0l_deg=-2.0,
            eta_af=0.95,
            f_rough=0.95,
        ),
        flap=FlapSpec(),
        fuselage=FuselageSpec(
            width_m=0.14,
            height_m=0.14,
            length_m=1.15,
            shape="box_tapered",
            k_taper=0.885,
            k_taper_side=0.85,
            swet_l0_m2=0.38,
            x_w_root_qc_m=0.35,
            cd_misc=0.0025,
        ),
        tail=TailSpec(
            arm_h_m=0.65,
            volume_h=0.50,
            volume_v=0.045,
            ar_h=4.0,
            ar_v=1.8,
            eta_h=0.90,
            airfoil_name="NACA 0009",
            tc_ratio=0.09,
            eta_af_t=0.92,
            cd_t=0.0068,
        ),
        gear=GearSpec(
            name="taildragger_faired",
            dq_m2=0.00211,
            mass_kg=0.25,
            mu_asphalt=0.04,
            mu_grass=0.08,
            x_main_m=0.36,
            z_cg_m=0.24,
        ),
        propulsion=PropulsionSpec(
            prop_name="generic_14x7",
            diameter_m=0.3556,
            pitch_m=0.1778,
            eta_p=0.72,
            eta_em=0.80,
            static_thrust_n=32.0,
            rpm_nominal=7500.0,
            avionics_power_w=18.0,
            servo_stall_power_w=36.0,
            go_around_thrust_factor=0.75,
        ),
        battery=BatterySpec(
            name="generic_4s2p",
            capacity_ah=8.0,
            nominal_voltage_v=14.8,
            V_0_v=16.4,
            k_1_v_per_ah=0.25,
            V_cutoff_v=12.0,
            mass_kg=0.65,
            i_max_a=60.0,
            dcir_ohm=0.025,
            peukert_n=1.05,
            peukert_rt_h=1.0,
            dod=0.80,
            go_around_ocv_v=15.0,
        ),
        structure=StructureSpec(
            spar_od_m=0.024,
            spar_thickness_m=0.001,
            boom_od_m=0.022,
            boom_thickness_m=0.0012,
            boom_length_m=0.65,
            n_lim_pos=3.8,
            n_lim_neg=-1.5,
            sf_ult=1.5,
        ),
        cardboard=CardboardSpec(flute="B", thickness_m=0.00285),
        joints=JointsSpec(
            d_pin_m=0.005,
            t_joint_m=0.001,
            e_edge_m=0.015,
            w_tab_m=0.030,
            n_bolts=2,
            n_shear=2,
            clearance_ratio=0.02,
        ),
        bom_items=[
            BomItem(
                item_id="B01",
                category="airframe",
                name="fuselage_shell",
                est_mass_kg=0.90,
                measured_mass_kg=0.92,
                x_arm_m=0.40,
                formula_rule="fixed",
                provenance="measured",
            ),
            BomItem(
                item_id="B02",
                category="wing",
                name="main_wing",
                est_mass_kg=0.55,
                measured_mass_kg=None,
                x_arm_m=0.40,
                formula_rule="wing",
                provenance="assumed",
            ),
            BomItem(
                item_id="B03",
                category="propulsion",
                name="motor_esc_prop",
                est_mass_kg=0.45,
                measured_mass_kg=0.46,
                x_arm_m=0.12,
                formula_rule="fixed",
                provenance="measured",
            ),
            BomItem(
                item_id="B04",
                category="battery",
                name="pack_4s2p",
                est_mass_kg=0.65,
                measured_mass_kg=0.65,
                x_arm_m=0.35,
                formula_rule="battery",
                provenance="measured",
            ),
            BomItem(
                item_id="B05",
                category="avionics",
                name="fc_servos_tail",
                est_mass_kg=0.55,
                measured_mass_kg=None,
                x_arm_m=0.62,
                formula_rule="fixed",
                provenance="assumed",
            ),
        ],
        fidelity=FidelityConfig.uniform("L1"),
    )


def _parse_spec_input(raw: Any) -> AircraftSpec:
    if isinstance(raw, AircraftSpec):
        return raw
    if isinstance(raw, str):
        try:
            loaded = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise PhysicsValidationError(f"Invalid YAML spec payload: {exc}") from exc
        if not isinstance(loaded, dict):
            raise PhysicsValidationError("YAML spec payload must be a mapping")
        if "schema_version" not in loaded:
            loaded = {**loaded, "schema_version": "1.1"}
        return AircraftSpec.model_validate(loaded)
    if isinstance(raw, dict):
        return AircraftSpec.model_validate(raw)
    raise PhysicsValidationError(f"Unsupported spec payload type: {type(raw).__name__}")


def _extract_spec_from_body(body: dict[str, Any]) -> AircraftSpec:
    if "spec" in body:
        if body["spec"] is None:
            raise PhysicsValidationError("'spec' must not be null")
        return _parse_spec_input(body["spec"])
    if "yaml" in body:
        if body["yaml"] is None:
            raise PhysicsValidationError("'yaml' must not be null")
        return _parse_spec_input(body["yaml"])
    if "wing" in body:
        return AircraftSpec.model_validate(body)
    return build_generic_sample_spec()


def _reject_nonfinite_json_constant(token: str) -> Any:
    raise HTTPException(
        status_code=422,
        detail=f"Non-finite JSON constant '{token}' is not allowed",
    )


async def _read_json_dict(request: Request) -> dict[str, Any]:
    raw_bytes = await request.body()
    if not raw_bytes or not raw_bytes.strip():
        return {}
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Request body must be valid UTF-8: {exc}") from exc
    try:
        parsed = json.loads(text, parse_constant=_reject_nonfinite_json_constant)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Malformed JSON payload: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=422,
            detail=f"JSON request body must be an object, got {type(parsed).__name__}",
        )
    return parsed


def _parse_strict_int(body: dict[str, Any], key: str, default: int) -> int:
    if key not in body:
        return default
    val = body[key]
    if isinstance(val, bool) or val is None or isinstance(val, float):
        raise PhysicsValidationError(f"'{key}' must be an integer, got {val!r}")
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        s = val.strip()
        if s.lstrip("+-").isdigit():
            try:
                return int(s)
            except ValueError as exc:
                raise PhysicsValidationError(f"Invalid integer for '{key}': {val!r}") from exc
    raise PhysicsValidationError(f"'{key}' must be an integer, got {val!r}")


def _parse_mode(val: Any, *, allow_none: bool = True, default: FidelityLevel | None = None) -> FidelityLevel | None:
    if val is None:
        if allow_none:
            return default
        raise PhysicsValidationError("mode must not be null")
    if val not in ("L0", "L1", "L2", "L3"):
        raise PhysicsValidationError(f"Invalid fidelity mode {val!r}; expected one of L0, L1, L2, L3")
    return val  # type: ignore[return-value]


def _parse_caliber(
    val: Any, *, allow_both: bool = False, default: CaliberMode | None = None
) -> CaliberMode | None:
    if val is None:
        return default
    allowed = ("limit", "bom", "both") if allow_both else ("limit", "bom")
    if val not in allowed:
        raise PhysicsValidationError(f"Invalid caliber {val!r}; expected one of {allowed}")
    return val  # type: ignore[return-value]


def _sanitize_json(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json(v) for v in obj]
    return obj


def _histogram(arr: np.ndarray, bins: int = 28) -> dict[str, Any]:
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return {"edges": [0.0, 1.0], "counts": [0]}
    counts, edges = np.histogram(finite, bins=bins)
    return {"edges": [float(x) for x in edges], "counts": [int(c) for c in counts]}


class Gate3CreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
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


_SAFE_CONFIG_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]+\.ya?ml$")
_VALID_LANGS = ("zh-TW", "en")


def _list_data_dir_configs(data_dir: Path) -> list[Path]:
    configs_dir = data_dir / "configs"
    if not configs_dir.is_dir():
        return []
    return sorted(
        p for p in configs_dir.iterdir() if p.is_file() and p.suffix.lower() in (".yaml", ".yml")
    )


def _safe_config_path(data_dir: Path, filename: str) -> Path:
    if (
        ".." in filename
        or "/" in filename
        or "\\" in filename
        or not _SAFE_CONFIG_NAME_RE.match(filename)
    ):
        raise HTTPException(status_code=400, detail=f"Invalid config filename: '{filename}'")
    configs_dir = (data_dir / "configs").resolve()
    target = (configs_dir / filename).resolve()
    if target.parent != configs_dir:
        raise HTTPException(status_code=400, detail=f"Invalid config path: '{filename}'")
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Config '{filename}' not found")
    return target


def _resolve_default_config(found: list[Path], requested: str | None) -> str | None:
    if not requested:
        return None
    req = requested.strip()
    names = [p.name for p in found]
    if req in names:
        return req
    for ext in (".yaml", ".yml"):
        if f"{req}{ext}" in names:
            return f"{req}{ext}"
    return None


def _parse_lang(val: Any, default: Literal["zh-TW", "en"] = "zh-TW") -> Literal["zh-TW", "en"]:
    if val is None:
        return default
    if val not in _VALID_LANGS:
        raise PhysicsValidationError(f"Invalid lang {val!r}; expected one of {_VALID_LANGS}")
    return val  # type: ignore[return-value]


def create_app(
    data_dir: str | Path | None = None,
    default_config: str | None = None,
    default_lang: Literal["zh-TW", "en"] = "zh-TW",
) -> FastAPI:
    """Create the offline-only vortra-core FastAPI workbench application."""
    validated_lang = _parse_lang(default_lang, default="zh-TW")
    app = FastAPI(
        title="vortra-core Offline Engineering Workbench",
        version=__version__,
        docs_url=None,
        redoc_url=None,
    )

    if data_dir is not None:
        resolved_dir = Path(data_dir)
        resolved_dir.mkdir(parents=True, exist_ok=True)
        gate3_path = resolved_dir / "gate3_logs.jsonl"
    else:
        resolved_dir = Path(tempfile.mkdtemp(prefix="vortra_web_"))
        gate3_path = resolved_dir / "gate3_logs.jsonl"

    app.state.data_dir = resolved_dir
    app.state.gate3_log_path = gate3_path
    app.state.default_config = default_config
    app.state.default_lang = validated_lang
    app.state.autotrim_lock = asyncio.Lock()

    @app.middleware("http")
    async def _security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers["Content-Security-Policy"] = _CSP_HEADER
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ValidationError)
    async def _pydantic_err_handler(_req: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": "ValidationError", "detail": str(exc)})

    @app.exception_handler(PhysicsValidationError)
    async def _val_err_handler(_req: Request, exc: PhysicsValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": "PhysicsValidationError", "detail": str(exc)})

    @app.exception_handler(PhysicsDomainError)
    async def _dom_err_handler(_req: Request, exc: PhysicsDomainError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": "PhysicsDomainError", "detail": str(exc)})

    @app.exception_handler(MissingFidelityDataError)
    async def _fid_err_handler(_req: Request, exc: MissingFidelityDataError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": "MissingFidelityDataError", "detail": str(exc)})

    @app.exception_handler(AppendOnlyViolationError)
    async def _append_err_handler(_req: Request, exc: AppendOnlyViolationError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error": "AppendOnlyViolationError", "detail": str(exc)})

    @app.exception_handler(VortraCoreError)
    async def _core_err_handler(_req: Request, exc: VortraCoreError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": type(exc).__name__, "detail": str(exc)})

    if _STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/api/health")
    async def api_health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "offline": True,
            "data_dir": str(app.state.data_dir),
            "default_config": app.state.default_config,
            "default_lang": app.state.default_lang,
        }

    @app.get("/api/configs")
    async def api_list_configs() -> dict[str, Any]:
        found = _list_data_dir_configs(app.state.data_dir)
        return {
            "configs": [{"filename": p.name, "stem": p.stem} for p in found],
            "default_config": _resolve_default_config(found, app.state.default_config),
            "default_lang": app.state.default_lang,
        }

    @app.get("/api/configs/{filename:path}")
    async def api_load_config(filename: str) -> dict[str, Any]:
        target = _safe_config_path(app.state.data_dir, filename)
        spec = AircraftSpec.from_yaml(target)
        spec_dict = _sanitize_json(spec.model_dump(mode="json"))
        return {"filename": target.name, "spec": spec_dict}

    @app.get("/api/sample-spec")
    async def api_sample_spec() -> dict[str, Any]:
        spec = build_generic_sample_spec()
        spec_dict = spec.model_dump(mode="json")
        yaml_text = yaml.safe_dump(spec_dict, sort_keys=False, allow_unicode=True)
        return {"spec": spec_dict, "yaml": yaml_text}

    @app.get("/api/presets")
    async def api_presets() -> dict[str, Any]:
        return get_presets_payload()

    @app.post("/api/spec/parse-yaml")
    async def api_spec_parse_yaml(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        raw_yaml = body.get("yaml")
        if not isinstance(raw_yaml, str) or not raw_yaml.strip():
            raise PhysicsValidationError("'yaml' must be a non-empty string")
        spec = _parse_spec_input(raw_yaml)
        return JSONResponse(_sanitize_json({"spec": spec.model_dump(mode="json")}))

    @app.post("/api/spec/to-yaml")
    async def api_spec_to_yaml(request: Request) -> Response:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        stem = "".join(c if (c.isalnum() or c in "-_") else "_" for c in spec.name) or "vortra_uav"
        data = spec.model_dump(mode="json")
        if spec.extensions and data.get("schema_version") == "1.1":
            data["schema_version"] = "1.2"
        yaml_text = yaml.safe_dump(
            _sanitize_json(data),
            sort_keys=False,
            allow_unicode=True,
        )
        return Response(
            content=yaml_text.encode("utf-8"),
            media_type="text/yaml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}.yaml"'},
        )

    @app.post("/api/solve")
    async def api_solve(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        mode = _parse_mode(body.get("mode"), allow_none=True, default=None)
        caliber = _parse_caliber(body.get("caliber"), allow_both=True, default=None)
        res = solve(spec, mode=mode, caliber=caliber)
        payload = res.model_dump(mode="json")
        if isinstance(res, SolveBundle):
            cd_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
            cd = compute_tw_ws_constraints(spec, mode=cd_mode, caliber=res.caliber)
            payload["constraints"] = cd.model_dump(mode="json")
        elif isinstance(res, DualCaliberBundle):
            cd_mode = mode if mode in ("L0", "L1") else "L1"
            cd = compute_tw_ws_constraints(spec, mode=cd_mode, caliber="limit")
            payload["constraints"] = cd.model_dump(mode="json")
        return JSONResponse(_sanitize_json(payload))

    @app.post("/api/autotrim")
    async def api_autotrim(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        req_payload: dict[str, Any] = {"spec": spec}
        if "spec" in body or "yaml" in body or "wing" not in body:
            for k, v in body.items():
                if k not in ("spec", "yaml"):
                    req_payload[k] = v
        req = AutoTrimRequest.model_validate(req_payload)

        lock: asyncio.Lock = app.state.autotrim_lock
        if lock.locked():
            raise HTTPException(status_code=409, detail="Auto-Trim job is already running")
        await lock.acquire()
        try:
            res = await asyncio.to_thread(auto_trim, req)
        finally:
            lock.release()
        return JSONResponse(_sanitize_json(res.model_dump(mode="json")))

    @app.post("/api/matrix")
    async def api_matrix(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        if "specs" in body:
            raw_specs = body["specs"]
            if not isinstance(raw_specs, list) or not raw_specs:
                raise PhysicsValidationError("'specs' must be a non-empty list")
            specs = [_parse_spec_input(item) for item in raw_specs]
        else:
            specs = [_extract_spec_from_body(body)]
        mode = _parse_mode(body.get("mode"), allow_none=True, default="L1")
        assert mode is not None
        caliber_raw = _parse_caliber(body.get("caliber"), allow_both=False, default="limit")
        caliber: Literal["limit", "bom"] = "bom" if caliber_raw == "bom" else "limit"
        include_redteam = bool(body.get("include_redteam", True))
        include_constraints = bool(body.get("include_constraints", True))

        mat = compare_configs(specs, mode=mode, caliber=caliber)
        out: dict[str, Any] = {"matrix": mat.model_dump(mode="json")}
        if include_redteam:
            rt_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
            out["redteam"] = [run_redteam_scenarios(s, mode=rt_mode).model_dump(mode="json") for s in specs]
        if include_constraints:
            cd_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
            out["constraints"] = [
                compute_tw_ws_constraints(s, mode=cd_mode, caliber=caliber).model_dump(mode="json")
                for s in specs
            ]
        return JSONResponse(_sanitize_json(out))

    @app.post("/api/montecarlo")
    async def api_montecarlo(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        n_samples = _parse_strict_int(body, "n_samples", 5000)
        seed = _parse_strict_int(body, "seed", 42)
        mode = _parse_mode(body.get("mode"), allow_none=True, default="L1")
        assert mode is not None
        caliber_raw = _parse_caliber(body.get("caliber"), allow_both=False, default="limit")
        caliber: Literal["limit", "bom"] = "bom" if caliber_raw == "bom" else "limit"
        bins = _parse_strict_int(body, "bins", 28)
        if bins < 1:
            raise PhysicsValidationError(f"'bins' must be >= 1, got {bins}")

        mc_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"
        summary, samples = run_monte_carlo(
            spec,
            n_samples=n_samples,
            seed=seed,
            mode=mc_mode,
            caliber=caliber,
            return_samples=True,
        )  # type: ignore[misc]
        assert isinstance(summary, MonteCarloSummary)

        hist_kpis = ("t_real_min", "v_stall_ms", "sf_spar", "sf_skin_90", "l_over_d", "oew_kg")
        histograms = {
            k: _histogram(np.asarray(samples[k], dtype=np.float64), bins=bins)
            for k in hist_kpis
            if k in samples
        }
        return JSONResponse(
            _sanitize_json(
                {
                    "summary": summary.model_dump(mode="json"),
                    "histograms": histograms,
                }
            )
        )

    @app.post("/api/sensitivity")
    async def api_sensitivity(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        kpi_val = body.get("kpi", "t_real_min")
        if not isinstance(kpi_val, str) or not kpi_val.strip():
            raise PhysicsValidationError("'kpi' must be a non-empty string")
        kpi = kpi_val.strip()
        array_raw = body.get("array_type", "L9")
        if array_raw not in ("L9", "L18"):
            raise PhysicsValidationError(f"Invalid array_type {array_raw!r}; expected 'L9' or 'L18'")
        array_type: Literal["L9", "L18"] = array_raw
        mode = _parse_mode(body.get("mode"), allow_none=True, default="L1")
        assert mode is not None
        caliber_raw = _parse_caliber(body.get("caliber"), allow_both=False, default="limit")
        caliber: Literal["limit", "bom"] = "bom" if caliber_raw == "bom" else "limit"
        anal_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"

        tor = run_tornado_sensitivity(spec, target_kpi=kpi, mode=anal_mode, caliber=caliber)
        tag = run_taguchi_sn(
            spec, array_type=array_type, target_kpi=kpi, mode=anal_mode, caliber=caliber
        )
        return JSONResponse(
            _sanitize_json(
                {
                    "tornado": tor.model_dump(mode="json"),
                    "taguchi": tag.model_dump(mode="json"),
                }
            )
        )

    @app.post("/api/advise")
    async def api_advise(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        mode = _parse_mode(body.get("mode"), allow_none=True, default=None)
        caliber_raw = _parse_caliber(body.get("caliber"), allow_both=False, default="limit")
        caliber: Literal["limit", "bom"] = "bom" if caliber_raw == "bom" else "limit"
        with_tornado = bool(body.get("with_tornado", True))

        bundle = solve_single(spec, mode=mode, caliber=caliber)
        tor = (
            run_tornado_sensitivity(
                spec,
                mode=mode if mode in ("L0", "L1") else "L1",
                caliber=caliber,
            )
            if with_tornado
            else None
        )
        report = advise(spec, bundle, tornado=tor)
        return JSONResponse(_sanitize_json(report.model_dump(mode="json")))

    @app.post("/api/pareto")
    async def api_pareto(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        pop_size = _parse_strict_int(body, "pop_size", 32)
        n_generations = _parse_strict_int(body, "n_generations", 15)
        seed = _parse_strict_int(body, "seed", 42)
        mode = _parse_mode(body.get("mode"), allow_none=True, default="L1")
        assert mode is not None
        caliber_raw = _parse_caliber(body.get("caliber"), allow_both=False, default="limit")
        caliber: Literal["limit", "bom"] = "bom" if caliber_raw == "bom" else "limit"
        anal_mode: FidelityLevel = mode if mode in ("L0", "L1") else "L1"

        res = run_pareto_nsga2(
            spec,
            pop_size=pop_size,
            n_generations=n_generations,
            seed=seed,
            mode=anal_mode,
            caliber=caliber,
        )
        return JSONResponse(_sanitize_json(res.model_dump(mode="json")))

    @app.get("/api/gate3")
    async def api_get_gate3(config_id: str | None = None, subsystem: str | None = None) -> dict[str, Any]:
        store = CalibrationStore(app.state.gate3_log_path)
        entries = store.list_entries(config_id=config_id, subsystem=subsystem)
        return {
            "log_path": str(store.log_path),
            "entries": [e.model_dump(mode="json") for e in entries],
        }

    @app.post("/api/gate3")
    async def api_post_gate3(request: Request) -> JSONResponse:
        body = await _read_json_dict(request)
        payload = Gate3CreatePayload.model_validate(body)
        store = CalibrationStore(app.state.gate3_log_path)
        entry, warn = store.record(
            id=payload.id,
            config_id=payload.config_id,
            predicted=payload.predicted,
            measured=payload.measured,
            unit=payload.unit,
            tolerance_spec=payload.tolerance_spec,
            status=payload.status,
            k_cal=payload.k_cal,
            operator=payload.operator,
            notes=payload.notes,
            subsystem=payload.subsystem,
            kpi=payload.kpi,
        )
        return JSONResponse(
            {
                "entry": entry.model_dump(mode="json"),
                "drift_warning": warn.message if warn is not None else None,
            }
        )

    @app.post("/api/export/{fmt}")
    async def api_export(fmt: str, request: Request) -> Response:
        fmt_l = fmt.lower().strip()
        valid = {"xlsx", "html", "tex", "param", "vspscript"}
        if fmt_l not in valid:
            raise HTTPException(status_code=400, detail=f"Unsupported export format '{fmt}'")

        body = await _read_json_dict(request)
        spec = _extract_spec_from_body(body)
        mode = _parse_mode(body.get("mode"), allow_none=True, default=None)
        caliber_raw = _parse_caliber(body.get("caliber"), allow_both=False, default="limit")
        caliber: Literal["limit", "bom"] = "bom" if caliber_raw == "bom" else "limit"
        stem = "".join(c if (c.isalnum() or c in "-_") else "_" for c in spec.name) or "vortra_uav"

        store = CalibrationStore(app.state.gate3_log_path)
        gate3_entries = store.list_entries(config_id=spec.name) or store.list_entries() or None

        if fmt_l == "xlsx":
            with tempfile.TemporaryDirectory(prefix="vortra_xlsx_") as tmpd:
                tmp_xlsx = Path(tmpd) / f"{stem}.xlsx"
                export_xlsx(
                    spec,
                    tmp_xlsx,
                    gate3_entries=gate3_entries,
                    mode=mode,
                    caliber=caliber,
                )
                content_bytes = tmp_xlsx.read_bytes()
            return Response(
                content=content_bytes,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f'attachment; filename="{stem}.xlsx"'},
            )

        if fmt_l == "html":
            lang = _parse_lang(body.get("lang"), default=app.state.default_lang)
            text = export_html(spec, mode=mode, caliber=caliber, lang=lang)
            return Response(
                content=text.encode("utf-8"),
                media_type="text/html; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{stem}.html"'},
            )

        if fmt_l == "tex":
            text = export_tex(spec, mode=mode, caliber=caliber)
            return Response(
                content=text.encode("utf-8"),
                media_type="application/x-tex; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{stem}.tex"'},
            )

        if fmt_l == "param":
            text = export_param(spec, mode=mode, caliber=caliber)
            return Response(
                content=text.encode("utf-8"),
                media_type="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{stem}.param"'},
            )

        text = export_vspscript(spec, mode=mode, caliber=caliber)
        return Response(
            content=text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}.vspscript"'},
        )

    return app


app = create_app()
