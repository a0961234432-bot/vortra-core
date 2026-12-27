#!/usr/bin/env bash
set -euo pipefail

export PYTHONUTF8=1

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

DATA_DIR=""
DATA_DIR_SET=0
CONFIG=""
HOST="127.0.0.1"
PORT="8765"
LANG_CODE="zh-TW"
OPEN_MODE="auto"

usage() {
  cat <<'EOF'
Usage: ./launch_workbench.sh [DATA_DIR] [OPTIONS]

Launch the offline vortra-core local workbench after running `vcore doctor`.

Arguments:
  DATA_DIR              Optional data directory (defaults to $VORTRA_DATA_DIR;
                        if unset, starts in Synthetic Sample mode).

Options:
  --data-dir DIR        Data directory containing configs/ and gate3_logs.jsonl
  --config NAME         Default YAML config filename or stem in <data-dir>/configs/
  --host ADDR           Bind host (default: 127.0.0.1)
  --port N              Bind port (default: 8765)
  --lang zh-TW|en       Default UI language (default: zh-TW)
  --open                Open the default browser once ready
  --no-open             Do not open a browser (recommended for headless/remote VMs)
  -h, --help            Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --data-dir)
      if [[ $# -lt 2 ]]; then
        echo "[FAIL] --data-dir requires a directory argument." >&2
        exit 2
      fi
      DATA_DIR="$2"
      DATA_DIR_SET=1
      shift 2
      ;;
    --config)
      if [[ $# -lt 2 ]]; then
        echo "[FAIL] --config requires a config name argument." >&2
        exit 2
      fi
      CONFIG="$2"
      shift 2
      ;;
    --host)
      if [[ $# -lt 2 ]]; then
        echo "[FAIL] --host requires a host address argument." >&2
        exit 2
      fi
      HOST="$2"
      shift 2
      ;;
    --port)
      if [[ $# -lt 2 ]]; then
        echo "[FAIL] --port requires a port number argument." >&2
        exit 2
      fi
      PORT="$2"
      shift 2
      ;;
    --lang)
      if [[ $# -lt 2 ]]; then
        echo "[FAIL] --lang requires zh-TW or en." >&2
        exit 2
      fi
      LANG_CODE="$2"
      shift 2
      ;;
    --open)
      OPEN_MODE="always"
      shift
      ;;
    --no-open)
      OPEN_MODE="never"
      shift
      ;;
    --)
      shift
      if [[ $# -gt 0 ]]; then
        if [[ "$DATA_DIR_SET" -eq 0 ]]; then
          DATA_DIR="$1"
          DATA_DIR_SET=1
          shift
        fi
        if [[ $# -gt 0 ]]; then
          echo "[FAIL] Unexpected extra positional argument: $1" >&2
          exit 2
        fi
      fi
      ;;
    -*)
      echo "[FAIL] Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ "$DATA_DIR_SET" -eq 1 ]]; then
        echo "[FAIL] Unexpected extra positional argument: $1" >&2
        exit 2
      fi
      DATA_DIR="$1"
      DATA_DIR_SET=1
      shift
      ;;
  esac
done

if [[ "$DATA_DIR_SET" -eq 0 && -n "${VORTRA_DATA_DIR:-}" ]]; then
  DATA_DIR="$VORTRA_DATA_DIR"
fi

while [[ "$DATA_DIR" != "/" && "$DATA_DIR" == */ ]]; do
  DATA_DIR="${DATA_DIR%/}"
done

if [[ -x "$ROOT_DIR/.venv/bin/vcore" ]]; then
  VCORE_CMD=("$ROOT_DIR/.venv/bin/vcore")
elif command -v uv >/dev/null 2>&1; then
  cd "$ROOT_DIR"
  VCORE_CMD=(uv run --no-sync --offline vcore)
else
  echo "[FAIL] 找不到 .venv/bin/vcore 與 uv 指令。" >&2
  echo "請先於 \"$ROOT_DIR\" 目錄執行 uv sync --locked --extra dev 安裝相依套件。" >&2
  exit 1
fi

SHOULD_OPEN=0
if [[ "$OPEN_MODE" == "always" ]]; then
  SHOULD_OPEN=1
elif [[ "$OPEN_MODE" == "auto" ]]; then
  if [[ -z "${SSH_CONNECTION:-}" && -z "${SSH_TTY:-}" ]]; then
    if [[ "$(uname -s)" == "Darwin" || -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
      SHOULD_OPEN=1
    fi
  fi
fi

DOCTOR_ARGS=(doctor --port "$PORT")
SERVE_ARGS=(serve --host "$HOST" --port "$PORT" --lang "$LANG_CODE")
if [[ -n "$DATA_DIR" ]]; then
  DOCTOR_ARGS+=(--data-dir "$DATA_DIR")
  SERVE_ARGS+=(--data-dir "$DATA_DIR")
fi
if [[ -n "$CONFIG" ]]; then
  DOCTOR_ARGS+=(--config "$CONFIG")
  SERVE_ARGS+=(--config "$CONFIG")
fi
if [[ "$SHOULD_OPEN" -eq 1 ]]; then
  SERVE_ARGS+=(--open)
fi

echo "=============================================================="
echo "  vortra-core 離線工程工作台 (100% Local / Zero Network)"
echo "  引擎目錄: $ROOT_DIR"
if [[ -z "$DATA_DIR" ]]; then
  echo "  執行模式: 內建合成範例機模式 (Synthetic Sample Mode)"
else
  echo "  資料目錄: $DATA_DIR"
fi
echo "  監聽位址: http://${HOST}:${PORT}/?lang=${LANG_CODE}"
echo "  關閉方式: 按 Ctrl+C 即可停機"
echo "=============================================================="
echo ""

set +e
"${VCORE_CMD[@]}" "${DOCTOR_ARGS[@]}"
DOCTOR_RC=$?
set -e
if [[ "$DOCTOR_RC" -ne 0 ]]; then
  echo "" >&2
  echo "[FAIL] 環境預檢 (vcore doctor) 未通過，已中止啟動。" >&2
  echo "請依上方 [FAIL] 與「建議處理」修正後再重新執行本啟動器。" >&2
  exit "$DOCTOR_RC"
fi

exec "${VCORE_CMD[@]}" "${SERVE_ARGS[@]}"
