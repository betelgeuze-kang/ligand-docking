#!/usr/bin/env bash
set -euo pipefail

# Build a release wheel for betelgeuze_engine_v2_native with an explicit
# target CPU architecture profile.
#
# Environment variables:
#   BETELGEUZE_NATIVE_ARCH:
#     "" or "portable" (default) -> portable x86-64 (SIGILL-safe, no host-specific ISA)
#     "x86-64-v3"                -> RUSTFLAGS="-C target-cpu=x86-64-v3" (AVX2 + FMA + BMI2)
#     "native"                   -> RUSTFLAGS="-C target-cpu=native" (host CPU ISA)
#
# Usage:
#   scripts/build_native_wheel.sh [--out-dir <dir>] [--arch <portable|x86-64-v3|native>] [--interpreter <python>]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
MANIFEST_PATH="${REPO_ROOT}/rust_engine_v2/Cargo.toml"

ARCH="${BETELGEUZE_NATIVE_ARCH:-portable}"
OUT_DIR=""
INTERPRETER="${PYTHON:-python3}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --out-dir requires a directory path" >&2
        exit 2
      fi
      OUT_DIR="$2"
      shift 2
      ;;
    --arch)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --arch requires a value (portable|x86-64-v3|native)" >&2
        exit 2
      fi
      ARCH="$2"
      shift 2
      ;;
    --interpreter)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --interpreter requires a python path" >&2
        exit 2
      fi
      INTERPRETER="$2"
      shift 2
      ;;
    -h|--help)
      sed -n '3,16p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

# Normalize empty arch to portable
if [[ -z "${ARCH}" ]]; then
  ARCH="portable"
fi

case "${ARCH}" in
  portable)
    export BETELGEUZE_NATIVE_ARCH="portable"
    # Ensure no stray host-specific target-cpu flags leak into portable wheels
    unset RUSTFLAGS || true
    ;;
  x86-64-v3)
    export BETELGEUZE_NATIVE_ARCH="x86-64-v3"
    export RUSTFLAGS="-C target-cpu=x86-64-v3"
    ;;
  native)
    export BETELGEUZE_NATIVE_ARCH="native"
    export RUSTFLAGS="-C target-cpu=native"
    ;;
  *)
    echo "ERROR: unsupported BETELGEUZE_NATIVE_ARCH='${ARCH}' (expected: portable, x86-64-v3, native)" >&2
    exit 2
    ;;
esac

if command -v maturin >/dev/null 2>&1; then
  MATURIN_BIN="$(command -v maturin)"
elif [[ -x "${HOME}/.local/bin/maturin" ]]; then
  MATURIN_BIN="${HOME}/.local/bin/maturin"
else
  echo "ERROR: maturin executable not found in PATH or ~/.local/bin/maturin" >&2
  exit 1
fi

CMD=("${MATURIN_BIN}" build --release --manifest-path "${MANIFEST_PATH}" --interpreter "${INTERPRETER}")
if [[ -n "${OUT_DIR}" ]]; then
  mkdir -p "${OUT_DIR}"
  CMD+=(--out "${OUT_DIR}")
fi

echo "[build_native_wheel] arch=${BETELGEUZE_NATIVE_ARCH} rustflags='${RUSTFLAGS:-}' out_dir='${OUT_DIR:-default}'" >&2
exec "${CMD[@]}"
