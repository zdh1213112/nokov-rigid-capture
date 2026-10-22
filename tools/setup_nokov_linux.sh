#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
SDK_WHEEL="${1:-${PROJECT_DIR}/vendor/nokov_python_sdk/nokovpy-3.0.1-py3-none-any.whl}"
SDK_DEST="${PROJECT_DIR}/vendor/nokov_python_sdk/nokovpy-3.0.1-py3-none-any.whl"
BASE_PYTHON="${NOKOV_PYTHON:-python3}"

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  echo "Usage: ./tools/setup_nokov_linux.sh [PATH_TO_VENDOR_WHEEL | --demo]"
  echo "Creates .venv. Use NOKOV_PYTHON=/path/to/python3.10 to choose the base Python."
  exit 0
fi
if [[ "${1:-}" != "--demo" && ! -f "${SDK_WHEEL}" ]]; then
  echo "error: NOKOV wheel missing: ${SDK_WHEEL}" >&2
  echo "Obtain the vendor wheel and pass its path; use --demo for hardware-free setup." >&2
  exit 2
fi
"${BASE_PYTHON}" -c 'import sys; assert sys.version_info >= (3, 10), "Python >=3.10 required"'
# Capture and wheel loading use only stdlib. Avoid requiring ensurepip or an
# Internet connection, including on Ubuntu installations without python3-venv.
"${BASE_PYTHON}" -m venv --without-pip "${PROJECT_DIR}/.venv"
VENV_PYTHON="${PROJECT_DIR}/.venv/bin/python"
if [[ "${1:-}" == "--demo" ]]; then
  "${VENV_PYTHON}" "${PROJECT_DIR}/capture.py" doctor --simulate --skip-live
else
  "${VENV_PYTHON}" "${PROJECT_DIR}/capture.py" doctor --skip-live --sdk-wheel "${SDK_WHEEL}"
  mkdir -p -- "$(dirname -- "${SDK_DEST}")"
  if [[ "$(realpath -- "${SDK_WHEEL}")" != "$(realpath -m -- "${SDK_DEST}")" ]]; then
    cp -- "${SDK_WHEEL}" "${SDK_DEST}"
  fi
fi
echo "This minimal venv runs capture without pip; the SDK is loaded from the local wheel."
echo "Ready. Activate with: source ${PROJECT_DIR}/.venv/bin/activate"
