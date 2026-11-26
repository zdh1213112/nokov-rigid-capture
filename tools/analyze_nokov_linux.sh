#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
cd -- "${PROJECT_DIR}"
exec "${SCRIPT_DIR}/run_python.sh" "${PROJECT_DIR}/examples/analyze_quality.py" "$@"
